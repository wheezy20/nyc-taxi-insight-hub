"""
Q2: Source, ingestion and bronze layer for NYC TLC Yellow Taxi data.

Flow per month:
  1. land_month   : download -> validate Parquet + checksum -> MinIO yellow/year=YYYY/month=MM/
  2. load_bronze  : MinIO -> bronze.yellow_trips (+ ingestion metadata), month replaced atomically
  3. manifest     : every attempt recorded in ops.ingestion_manifest (and a JSON copy in MinIO)

Idempotency rules:
  - Same file (same sha256) already landed AND loaded -> no-op, status 'skipped_unchanged'.
  - Different file for same month (TLC republished)  -> month replaced in one transaction.
  - Missing source file                              -> status 'source_missing', task fails loudly.
  - New source column                                -> added to bronze, logged as schema drift.
  - Required column missing                          -> status 'failed_schema', nothing loaded.

CLI (for demos before Airflow exists):
  python ingest.py --month 2025-01
  python ingest.py --zones
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import os
import tempfile
import uuid
from datetime import datetime, timezone

import psycopg2
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import requests
from minio import Minio

log = logging.getLogger("ingest")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

BASE_URL = os.getenv("TLC_BASE_URL", "https://d37ci6vzurychx.cloudfront.net/trip-data")
ZONE_URL = os.getenv("TLC_ZONE_URL", "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv")
BUCKET = os.getenv("MINIO_BUCKET", "tlc-raw")
SAMPLE_FRACTION = float(os.getenv("DEMO_SAMPLE_FRACTION", "1.0"))
HEADERS = {"User-Agent": "nyc-taxi-insight-hub/1.0 (academic project)"}

# ---------------------------------------------------------------- source contract
# Column names are lower-cased on load (TLC has used both Airport_fee and airport_fee).
# cbd_congestion_fee is deliberately NOT in the contract: it appears from Jan 2025 and is
# handled as schema drift, which is exactly the behaviour Q2.5 asks us to demonstrate.
CONTRACT: dict[str, pa.DataType] = {
    "vendorid": pa.int64(),
    "tpep_pickup_datetime": pa.timestamp("us"),
    "tpep_dropoff_datetime": pa.timestamp("us"),
    "passenger_count": pa.float64(),   # float in source, nulls common
    "trip_distance": pa.float64(),
    "ratecodeid": pa.float64(),        # float in source, nulls common
    "store_and_fwd_flag": pa.string(),
    "pulocationid": pa.int64(),
    "dolocationid": pa.int64(),
    "payment_type": pa.int64(),
    "fare_amount": pa.float64(),
    "extra": pa.float64(),
    "mta_tax": pa.float64(),
    "tip_amount": pa.float64(),
    "tolls_amount": pa.float64(),
    "improvement_surcharge": pa.float64(),
    "total_amount": pa.float64(),
    "congestion_surcharge": pa.float64(),
    "airport_fee": pa.float64(),
}
REQUIRED = {"tpep_pickup_datetime", "tpep_dropoff_datetime", "pulocationid", "dolocationid",
            "fare_amount", "total_amount", "trip_distance", "payment_type"}
PG_TYPES = {pa.int64(): "bigint", pa.int32(): "bigint", pa.float64(): "double precision",
            pa.float32(): "double precision", pa.string(): "text", pa.large_string(): "text",
            pa.timestamp("us"): "timestamp", pa.timestamp("ns"): "timestamp"}


class SourceMissing(Exception):
    pass


class SchemaViolation(Exception):
    pass


# ---------------------------------------------------------------- connections
def pg():
    return psycopg2.connect(host=os.getenv("PGHOST", "postgres"), dbname="warehouse",
                            user="loader", password=os.environ["LOADER_PASSWORD"])


def minio_client() -> Minio:
    mc = Minio(os.getenv("MINIO_ENDPOINT", "minio:9000"), access_key=os.environ["MINIO_ROOT_USER"],
               secret_key=os.environ["MINIO_ROOT_PASSWORD"], secure=False)
    ensure_bucket(mc)
    return mc


def ensure_bucket(mc: Minio, attempts: int = 10):
    """Health check + idempotent bucket creation (replaces the old minio/mc init container)."""
    import time
    for i in range(attempts):
        try:
            if not mc.bucket_exists(BUCKET):
                mc.make_bucket(BUCKET)
                log.info("Created bucket %s", BUCKET)
            return
        except Exception as e:
            log.warning("MinIO not ready (attempt %d/%d): %s", i + 1, attempts, e)
            time.sleep(3)
    raise RuntimeError("MinIO did not become available")


def object_key(year: int, month: int) -> str:
    return f"yellow/year={year:04d}/month={month:02d}/yellow_tripdata_{year:04d}-{month:02d}.parquet"


# ---------------------------------------------------------------- DDL
DDL = """
CREATE TABLE IF NOT EXISTS ops.ingestion_manifest (
    batch_id          uuid PRIMARY KEY,
    dataset           text NOT NULL,
    source_month      date,
    source_url        text,
    object_key        text,
    file_size_bytes   bigint,
    sha256            text,
    schema_hash       text,
    schema_version    int,
    columns           jsonb,
    new_columns       jsonb,
    row_count_source  bigint,
    row_count_loaded  bigint,
    sample_fraction   numeric,
    status            text NOT NULL,
    error             text,
    started_at        timestamptz NOT NULL,
    finished_at       timestamptz
);
CREATE TABLE IF NOT EXISTS bronze.yellow_trips (
    _row_id           text PRIMARY KEY,       -- batch_id:source_row_number (technical id)
    _batch_id         uuid NOT NULL,
    _source_file      text NOT NULL,
    _source_month     date NOT NULL,
    _source_row_number bigint NOT NULL,
    _ingested_at      timestamptz NOT NULL,
    {cols}
);
CREATE INDEX IF NOT EXISTS ix_bronze_trips_month ON bronze.yellow_trips (_source_month);
CREATE TABLE IF NOT EXISTS ops.pipeline_run_signals (
    run_id       text NOT NULL,
    signal       text NOT NULL,
    value        numeric,
    threshold    numeric,
    status       text,
    detail       text,
    recorded_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, signal)
);
CREATE TABLE IF NOT EXISTS bronze.taxi_zone_lookup (
    locationid int, borough text, zone text, service_zone text,
    _batch_id uuid, _source_file text, _ingested_at timestamptz
);
""".replace("{cols}", ",\n    ".join(f"{c} {PG_TYPES[t]}" for c, t in CONTRACT.items()))


def ensure_tables(cur):
    cur.execute(DDL)


# ---------------------------------------------------------------- manifest
def write_manifest(cur, rec: dict):
    cols = list(rec.keys())
    vals = [json.dumps(v) if isinstance(v, (list, dict)) else v for v in rec.values()]
    cur.execute(
        f"INSERT INTO ops.ingestion_manifest ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))}) "
        f"ON CONFLICT (batch_id) DO UPDATE SET " + ",".join(f"{c}=EXCLUDED.{c}" for c in cols),
        vals,
    )


def manifest_json_to_minio(mc: Minio, rec: dict, key: str):
    body = json.dumps(rec, default=str, indent=2).encode()
    mc.put_object(BUCKET, key, io.BytesIO(body), len(body), content_type="application/json")


# ---------------------------------------------------------------- helpers
def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_parquet(path: str) -> bool:
    with open(path, "rb") as f:
        head = f.read(4)
        f.seek(-4, os.SEEK_END)
        tail = f.read(4)
    return head == b"PAR1" and tail == b"PAR1"


def schema_hash(schema: pa.Schema) -> str:
    sig = ",".join(sorted(f"{f.name.lower()}:{f.type}" for f in schema))
    return hashlib.sha256(sig.encode()).hexdigest()[:16]


def schema_version(cur, shash: str) -> int:
    cur.execute("SELECT schema_version FROM ops.ingestion_manifest WHERE schema_hash=%s "
                "AND schema_version IS NOT NULL LIMIT 1", (shash,))
    row = cur.fetchone()
    if row:
        return row[0]
    cur.execute("SELECT COALESCE(MAX(schema_version),0)+1 FROM ops.ingestion_manifest")
    return cur.fetchone()[0]


# ---------------------------------------------------------------- 1. landing
def land_month(year: int, month: int) -> dict:
    """Download, validate and store one monthly file in MinIO. Idempotent on sha256."""
    url = f"{BASE_URL}/yellow_tripdata_{year:04d}-{month:02d}.parquet"
    key = object_key(year, month)
    mc = minio_client()
    log.info("Checking source %s", url)
    head = requests.head(url, headers=HEADERS, timeout=30)
    if head.status_code != 200:
        raise SourceMissing(f"Source file not available (HTTP {head.status_code}): {url}")

    # Cheap idempotency pre-check: object already landed from the same URL with the same
    # byte size -> reuse its recorded sha256 instead of downloading 60MB again.
    try:
        stat = mc.stat_object(BUCKET, key)
        meta = stat.metadata or {}
        if (meta.get("x-amz-meta-source_url") == url
                and str(stat.size) == head.headers.get("Content-Length")
                and meta.get("x-amz-meta-sha256")):
            log.info("Landing skipped: %s already in MinIO (same source and size)", key)
            return {"url": url, "key": key, "size": stat.size,
                    "sha256": meta["x-amz-meta-sha256"], "landed": False}
    except Exception:
        pass

    with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as tmp:
        with requests.get(url, headers=HEADERS, stream=True, timeout=300) as r:
            r.raise_for_status()
            for chunk in r.iter_content(1 << 20):
                tmp.write(chunk)
        path = tmp.name
    try:
        size = os.path.getsize(path)
        if size < 1024 or not is_parquet(path):
            raise SchemaViolation(f"Downloaded file is not valid Parquet ({size} bytes)")
        digest = sha256_file(path)

        # Idempotency: if the identical object is already landed, do not re-upload
        try:
            stat = mc.stat_object(BUCKET, key)
            if (stat.metadata or {}).get("x-amz-meta-sha256") == digest:
                log.info("Landing skipped: %s already in MinIO with same sha256", key)
                return {"url": url, "key": key, "size": size, "sha256": digest, "landed": False}
        except Exception:
            pass
        mc.fput_object(BUCKET, key, path, content_type="application/octet-stream",
                       metadata={"sha256": digest, "source_url": url})
        log.info("Landed %s (%d bytes, sha256=%s)", key, size, digest[:12])
        return {"url": url, "key": key, "size": size, "sha256": digest, "landed": True}
    finally:
        os.remove(path)


# ---------------------------------------------------------------- 2. bronze load
def _conform(table: pa.Table, cur) -> tuple[pa.Table, list[str]]:
    """Lower-case names, check required columns, cast to contract, add drift columns to bronze."""
    table = table.rename_columns([c.lower() for c in table.column_names])
    missing = REQUIRED - set(table.column_names)
    if missing:
        raise SchemaViolation(f"Required columns missing from source: {sorted(missing)}")

    cur.execute("SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='bronze' AND table_name='yellow_trips'")
    existing = {r[0] for r in cur.fetchall()}
    new_cols = [c for c in table.column_names if c not in existing]
    for c in new_cols:
        pg_type = PG_TYPES.get(table.schema.field(c).type, "text")
        log.warning("SCHEMA DRIFT: source added column '%s' (%s); adding to bronze", c, pg_type)
        cur.execute(f'ALTER TABLE bronze.yellow_trips ADD COLUMN IF NOT EXISTS "{c}" {pg_type}')

    arrays, names = [], []
    for c in table.column_names:
        target = CONTRACT.get(c)
        col = table[c]
        if target is not None and col.type != target:
            col = col.cast(target, safe=False)
        if pa.types.is_timestamp(col.type) and col.type.unit != "us":
            col = col.cast(pa.timestamp("us"))
        arrays.append(col)
        names.append(c)
    return pa.table(arrays, names=names), new_cols


def _sample(table: pa.Table) -> pa.Table:
    """Deterministic systematic sample (every k-th row) so re-runs are reproducible."""
    if SAMPLE_FRACTION >= 1.0:
        return table
    step = max(1, round(1 / SAMPLE_FRACTION))
    return table.take(pa.array(range(0, table.num_rows, step)))


def ingest_month(year: int, month: int, force: bool = False) -> dict:
    """Full Q2 flow for one month. Returns the manifest record."""
    batch_id = str(uuid.uuid4())
    source_month = f"{year:04d}-{month:02d}-01"
    rec = {"batch_id": batch_id, "dataset": "yellow_tripdata", "source_month": source_month,
           "status": "started", "started_at": datetime.now(timezone.utc).isoformat(),
           "sample_fraction": SAMPLE_FRACTION}
    mc = minio_client()
    conn = pg()
    conn.autocommit = False
    cur = conn.cursor()
    ensure_tables(cur)
    conn.commit()
    try:
        landed = land_month(year, month)
        rec.update(source_url=landed["url"], object_key=landed["key"],
                   file_size_bytes=landed["size"], sha256=landed["sha256"])

        # Skip if this exact file is already successfully loaded at this sample fraction
        cur.execute("""SELECT batch_id FROM ops.ingestion_manifest
                       WHERE source_month=%s AND sha256=%s AND sample_fraction=%s
                         AND status IN ('loaded','loaded_with_drift')
                       ORDER BY finished_at DESC LIMIT 1""",
                    (source_month, landed["sha256"], SAMPLE_FRACTION))
        prior = cur.fetchone()
        if prior and not force:
            rec.update(status="skipped_unchanged", finished_at=datetime.now(timezone.utc).isoformat(),
                       error=f"identical file already loaded in batch {prior[0]}")
            write_manifest(cur, rec)
            conn.commit()
            log.info("Bronze load skipped: %s unchanged (batch %s)", source_month, prior[0])
            return rec

        resp = mc.get_object(BUCKET, landed["key"])
        try:
            table = pq.read_table(io.BytesIO(resp.read()))
        finally:
            resp.close()
            resp.release_conn()
        rec["row_count_source"] = table.num_rows
        rec["columns"] = [f"{f.name}:{f.type}" for f in table.schema]
        rec["schema_hash"] = schema_hash(table.schema)
        rec["schema_version"] = schema_version(cur, rec["schema_hash"])

        table, new_cols = _conform(table, cur)
        rows = pa.array(range(table.num_rows), pa.int64())
        table = table.append_column("_source_row_number", rows)
        table = _sample(table)
        rec["new_columns"] = new_cols

        now = datetime.now(timezone.utc)
        n = table.num_rows
        meta = {
            "_row_id": pa.array([f"{batch_id}:{i}" for i in table["_source_row_number"].to_pylist()]),
            "_batch_id": pa.array([batch_id] * n),
            "_source_file": pa.array([landed["key"]] * n),
            "_source_month": pa.array([source_month] * n),
            "_ingested_at": pa.array([now.isoformat()] * n),
        }
        for name, arr in meta.items():
            table = table.append_column(name, arr)

        # Atomic month replace: delete + COPY in ONE transaction
        cur.execute("DELETE FROM bronze.yellow_trips WHERE _source_month=%s", (source_month,))
        deleted = cur.rowcount
        buf = io.BytesIO()
        pacsv.write_csv(table, buf, pacsv.WriteOptions(include_header=False))
        buf.seek(0)
        cols = ",".join(f'"{c}"' for c in table.column_names)
        cur.copy_expert(f"COPY bronze.yellow_trips ({cols}) FROM STDIN WITH (FORMAT csv)", buf)
        rec["row_count_loaded"] = n
        rec["status"] = "loaded_with_drift" if new_cols else "loaded"
        rec["finished_at"] = datetime.now(timezone.utc).isoformat()
        if deleted:
            rec["error"] = f"re-run: replaced {deleted} rows from earlier batch"
        write_manifest(cur, rec)
        conn.commit()
        log.info("Bronze loaded %s: %d of %d source rows (sample %.2f), replaced %d, drift=%s",
                 source_month, n, rec["row_count_source"], SAMPLE_FRACTION, deleted, new_cols)
        return rec

    except SourceMissing as e:
        conn.rollback()
        rec.update(status="source_missing", error=str(e))
        raise
    except SchemaViolation as e:
        conn.rollback()
        rec.update(status="failed_schema", error=str(e))
        raise
    except Exception as e:
        conn.rollback()
        rec.update(status="failed", error=f"{type(e).__name__}: {e}")
        raise
    finally:
        if rec["status"] not in ("loaded", "loaded_with_drift", "skipped_unchanged"):
            rec["finished_at"] = datetime.now(timezone.utc).isoformat()
            write_manifest(cur, rec)
            conn.commit()
            log.error("Ingestion %s for %s: %s", rec["status"], source_month, rec.get("error"))
        try:
            manifest_json_to_minio(mc, rec, f"manifests/yellow/{source_month[:7]}/{batch_id}.json")
        except Exception as e:  # manifest copy must never hide the real outcome
            log.warning("Could not write JSON manifest to MinIO: %s", e)
        cur.close()
        conn.close()


# ---------------------------------------------------------------- zone lookup
def ingest_zones() -> dict:
    batch_id = str(uuid.uuid4())
    r = requests.get(ZONE_URL, headers=HEADERS, timeout=60)
    r.raise_for_status()
    body = r.content
    digest = hashlib.sha256(body).hexdigest()
    key = "reference/taxi_zone_lookup.csv"
    mc = minio_client()
    mc.put_object(BUCKET, key, io.BytesIO(body), len(body), content_type="text/csv",
                  metadata={"sha256": digest})
    table = pacsv.read_csv(io.BytesIO(body))
    conn = pg()
    cur = conn.cursor()
    ensure_tables(cur)
    cur.execute("TRUNCATE bronze.taxi_zone_lookup")
    now = datetime.now(timezone.utc).isoformat()
    rows = [(int(a), b, c, d, batch_id, key, now) for a, b, c, d in zip(
        table["LocationID"].to_pylist(), table["Borough"].to_pylist(),
        table["Zone"].to_pylist(), table["service_zone"].to_pylist())]
    cur.executemany("INSERT INTO bronze.taxi_zone_lookup VALUES (%s,%s,%s,%s,%s,%s,%s)", rows)
    rec = {"batch_id": batch_id, "dataset": "taxi_zone_lookup", "source_url": ZONE_URL,
           "object_key": key, "file_size_bytes": len(body), "sha256": digest,
           "row_count_source": len(rows), "row_count_loaded": len(rows), "status": "loaded",
           "started_at": now, "finished_at": datetime.now(timezone.utc).isoformat()}
    write_manifest(cur, rec)
    conn.commit()
    conn.close()
    log.info("Zone lookup loaded: %d zones", len(rows))
    return rec


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--month", help="YYYY-MM")
    p.add_argument("--zones", action="store_true")
    p.add_argument("--force", action="store_true", help="reload even if unchanged")
    a = p.parse_args()
    if a.zones:
        ingest_zones()
    if a.month:
        y, m = map(int, a.month.split("-"))
        print(json.dumps(ingest_month(y, m, force=a.force), indent=2, default=str))
