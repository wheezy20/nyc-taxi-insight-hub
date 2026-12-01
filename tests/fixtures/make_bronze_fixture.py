"""
Builds a small synthetic bronze layer (6 months, deliberate defects) so dbt models and
tests can run without downloading TLC data. Used for CI-style tests and dev.

    LOADER_PASSWORD=... PGHOST=localhost python tests/fixtures/make_bronze_fixture.py
"""
import os
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "airflow", "dags"))
from include import ingest  # noqa: E402

random.seed(42)
ZONES = [(1, "EWR", "Newark Airport", "EWR"), (132, "Queens", "JFK Airport", "Airports"),
         (138, "Queens", "LaGuardia Airport", "Airports"), (161, "Manhattan", "Midtown Center", "Yellow Zone"),
         (162, "Manhattan", "Midtown East", "Yellow Zone"), (236, "Manhattan", "Upper East Side North", "Yellow Zone"),
         (237, "Manhattan", "Upper East Side South", "Yellow Zone"), (79, "Manhattan", "East Village", "Yellow Zone"),
         (181, "Brooklyn", "Park Slope", "Boro Zone"), (7, "Queens", "Astoria", "Boro Zone"),
         (69, "Bronx", "East Concourse/Concourse Village", "Boro Zone"), (206, "Staten Island", "Saint George/New Brighton", "Boro Zone"),
         (264, "Unknown", "N/A", "N/A"), (265, "N/A", "Outside of NYC", "N/A")]
ZONE_IDS = [z[0] for z in ZONES if z[0] < 264]
MONTHS = [(2024, 10), (2024, 11), (2024, 12), (2025, 1), (2025, 2), (2025, 3)]


def trip(year, month):
    start = datetime(year, month, 1) + timedelta(seconds=random.randint(0, 27 * 86400))
    dist = round(random.uniform(0.5, 12), 2)
    dur = timedelta(minutes=max(2, dist * random.uniform(2.5, 5)))
    fare = round(3 + dist * 2.8, 2)
    pay = random.choices([1, 2, 3, 4], [70, 25, 3, 2])[0]
    tip = round(fare * random.uniform(0.1, 0.25), 2) if pay == 1 else 0.0
    pu, do = random.choice(ZONE_IDS), random.choice(ZONE_IDS)
    cong = 2.5
    airport = 1.75 if pu in (132, 138) else 0.0
    cbd = 0.75 if (year, month) >= (2025, 1) else None
    total = round(fare + 1 + 0.5 + tip + 1 + cong + airport + (cbd or 0), 2)
    return dict(vendorid=random.choice([1, 2]), tpep_pickup_datetime=start, tpep_dropoff_datetime=start + dur,
                passenger_count=1.0, trip_distance=dist, ratecodeid=2.0 if pu == 132 else 1.0,
                store_and_fwd_flag="N", pulocationid=pu, dolocationid=do, payment_type=pay,
                fare_amount=fare, extra=1.0, mta_tax=0.5, tip_amount=tip, tolls_amount=0.0,
                improvement_surcharge=1.0, total_amount=total, congestion_surcharge=cong,
                airport_fee=airport, cbd_congestion_fee=cbd)


def defects(year, month):
    base = trip(year, month)
    out = []
    d = dict(base); d["tpep_dropoff_datetime"] = d["tpep_pickup_datetime"] - timedelta(minutes=5); out.append(d)
    d = dict(trip(year, month)); d["fare_amount"] = -12.0; d["total_amount"] = -15.5; d["payment_type"] = 4; out.append(d)
    d = dict(trip(year, month)); d["trip_distance"] = 0.0; out.append(d)
    d = dict(trip(year, month)); d["pulocationid"] = 264; out.append(d)
    d = dict(trip(year, month)); d["payment_type"] = 9; out.append(d)
    d = dict(trip(year, month)); d["ratecodeid"] = 99.0; out.append(d)
    d = dict(trip(year, month)); d["trip_distance"] = 300.0; out.append(d)
    d = dict(trip(year, month)); d["tpep_dropoff_datetime"] = d["tpep_pickup_datetime"] + timedelta(hours=9); out.append(d)
    d = dict(trip(year, month)); d["tpep_pickup_datetime"] = datetime(2009, 1, 1); d["tpep_dropoff_datetime"] = datetime(2009, 1, 1, 0, 10); out.append(d)
    dup = trip(year, month); out += [dup, dict(dup)]
    return out


def main(n_per_month=2000):
    conn = ingest.pg()
    cur = conn.cursor()
    ingest.ensure_tables(cur)
    cur.execute('ALTER TABLE bronze.yellow_trips ADD COLUMN IF NOT EXISTS cbd_congestion_fee double precision')
    cur.execute("TRUNCATE bronze.yellow_trips, bronze.taxi_zone_lookup, ops.ingestion_manifest")
    now = datetime.now(timezone.utc)
    zb = str(uuid.uuid4())
    for z in ZONES:
        cur.execute("INSERT INTO bronze.taxi_zone_lookup VALUES (%s,%s,%s,%s,%s,%s,%s)", (*z, zb, "fixture", now))
    cols = None
    for y, m in MONTHS:
        batch = str(uuid.uuid4())
        rows = [trip(y, m) for _ in range(n_per_month)] + defects(y, m)
        for i, r in enumerate(rows):
            if (y, m) < (2025, 1):
                r.pop("cbd_congestion_fee", None)
            r.update(_row_id=f"{batch}:{i}", _batch_id=batch, _source_file=f"fixture/{y}-{m:02d}",
                     _source_month=f"{y}-{m:02d}-01", _source_row_number=i, _ingested_at=now)
            cols = list(r.keys())
            cur.execute(f"INSERT INTO bronze.yellow_trips ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})",
                        list(r.values()))
        cur.execute("""INSERT INTO ops.ingestion_manifest (batch_id, dataset, source_month, status, row_count_source,
                       row_count_loaded, sample_fraction, schema_version, started_at, finished_at)
                       VALUES (%s,'yellow_tripdata',%s,'loaded',%s,%s,1.0,1,%s,%s)""",
                    (batch, f"{y}-{m:02d}-01", len(rows), len(rows), now, now))
    conn.commit()
    print(f"fixture loaded: {len(MONTHS)} months x {n_per_month}+defects rows")


if __name__ == "__main__":
    main()
