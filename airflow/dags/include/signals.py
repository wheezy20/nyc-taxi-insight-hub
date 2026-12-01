"""
Q5.4 operational signals, recorded per pipeline run in ops.pipeline_run_signals and published
to analytics.pipeline_health by dbt.

  1. data_freshness_days   : days since the last successful ingestion
  2. source_lag_months     : months between the latest loaded source month and today (TLC publishes ~2 months late)
  3. volume_vs_prior_pct   : latest month source rows vs the month before (sudden drops = late/partial data)
  4. rejected_row_rate_pct : share of records marked invalid in silver for the latest month
  5. dbt_test_pass_rate_pct: from dbt's run_results.json
"""
from __future__ import annotations

import json
import logging
import os

import psycopg2

from include import ingest

log = logging.getLogger("signals")

THRESHOLDS = {
    "data_freshness_days": 45,
    "source_lag_months": 4,
    "volume_vs_prior_pct": -25,     # alert if volume falls more than 25%
    "rejected_row_rate_pct": 10,
    "dbt_test_pass_rate_pct": 100,
}


def _transformer_conn():
    return psycopg2.connect(host=os.getenv("PGHOST", "postgres"), dbname="warehouse",
                            user="transformer", password=os.environ["TRANSFORMER_PASSWORD"])


def dbt_test_pass_rate(run_results_path: str = "/opt/dbt/target/run_results.json"):
    try:
        with open(run_results_path) as f:
            results = json.load(f)["results"]
    except FileNotFoundError:
        return None, "run_results.json not found"
    tests = [r for r in results if r["unique_id"].startswith("test.")]
    if not tests:
        return None, "no tests in last dbt invocation"
    passed = sum(1 for r in tests if r["status"] in ("pass", "warn"))
    failed = [r["unique_id"].split(".")[-1] for r in tests if r["status"] in ("fail", "error")]
    return round(100.0 * passed / len(tests), 2), f"{passed}/{len(tests)} passed; failed: {failed[:5]}"


def compute_and_record(run_id: str) -> dict:
    signals = {}
    with ingest.pg() as conn, conn.cursor() as cur:
        ingest.ensure_tables(cur)
        cur.execute("""
            select extract(epoch from now() - max(finished_at)) / 86400,
                   (extract(year from age(now(), max(source_month))) * 12
                    + extract(month from age(now(), max(source_month))))
            from ops.ingestion_manifest
            where dataset = 'yellow_tripdata' and status in ('loaded', 'loaded_with_drift', 'skipped_unchanged')""")
        fresh, lag = cur.fetchone()
        signals["data_freshness_days"] = (fresh, "days since last successful load")
        signals["source_lag_months"] = (lag, "TLC publishes about 2 months after month end")

        cur.execute("""
            with m as (select distinct on (source_month) source_month, row_count_source
                       from ops.ingestion_manifest
                       where dataset = 'yellow_tripdata' and status in ('loaded', 'loaded_with_drift')
                       order by source_month, finished_at desc)
            select source_month, row_count_source,
                   lag(row_count_source) over (order by source_month)
            from m order by source_month desc limit 1""")
        row = cur.fetchone()
        if row and row[2]:
            pct = round(100.0 * (row[1] - row[2]) / row[2], 2)
            signals["volume_vs_prior_pct"] = (pct, f"{row[0]}: {row[1]} vs prior {row[2]} source rows")

    try:
        with _transformer_conn() as tconn, tconn.cursor() as tcur:
            tcur.execute("""
                select source_month, invalid_pct from analytics.reconciliation_bronze_silver
                order by source_month desc limit 1""")
            r = tcur.fetchone()
            if r:
                signals["rejected_row_rate_pct"] = (r[1], f"invalid records in {r[0]}")
    except Exception as e:  # analytics may not exist on the very first run
        log.warning("rejected_row_rate unavailable: %s", e)

    rate, detail = dbt_test_pass_rate()
    if rate is not None:
        signals["dbt_test_pass_rate_pct"] = (rate, detail)

    out = {}
    with ingest.pg() as conn, conn.cursor() as cur:
        for name, (value, detail) in signals.items():
            thr = THRESHOLDS[name]
            if value is None:
                status = "unknown"
            elif name in ("volume_vs_prior_pct",):
                status = "alert" if value < thr else "ok"
            elif name == "dbt_test_pass_rate_pct":
                status = "alert" if value < thr else "ok"
            else:
                status = "alert" if value > thr else "ok"
            cur.execute("""insert into ops.pipeline_run_signals (run_id, signal, value, threshold, status, detail)
                           values (%s,%s,%s,%s,%s,%s)
                           on conflict (run_id, signal) do update
                           set value=excluded.value, status=excluded.status, detail=excluded.detail,
                               recorded_at=now()""",
                        (run_id, name, value, thr, status, detail))
            out[name] = {"value": float(value) if value is not None else None, "threshold": thr,
                         "status": status, "detail": detail}
            log.log(logging.WARNING if status == "alert" else logging.INFO,
                    "SIGNAL %s = %s (threshold %s) -> %s | %s", name, value, thr, status, detail)
    return out
