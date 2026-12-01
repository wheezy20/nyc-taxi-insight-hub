# Source contract (Q2.1) and operational behaviour (Q2.5)

## Source

| Item | Value |
|---|---|
| Publisher | NYC Taxi & Limousine Commission (TLC), Trip Record Data page: https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page |
| URL pattern | `https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_YYYY-MM.parquet` |
| Period per file | One calendar month of trips, by pickup date (a few records fall outside the month; flagged in silver) |
| Format | Apache Parquet, one file per month, roughly 3 to 4 million rows |
| Publication lag | About two months after month end |
| Months used | 2024-10 to 2025-03 (six consecutive months; spans the Jan 2025 congestion-pricing schema change) |
| Zone lookup | `https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv` (LocationID, Borough, Zone, service_zone; 265 rows) |
| Licence / usage | Public NYC Open Data, free to use. Records are supplied by technology vendors; TLC states it does not guarantee their accuracy or completeness. No rider or driver identity is present. |

## Expected columns (contract)

Names are lower-cased on load because TLC has used both `Airport_fee` and `airport_fee`.

| Column | Type in bronze | Required | Meaning |
|---|---|---|---|
| vendorid | bigint | | 1 Creative Mobile, 2 Curb, 6 Myle, 7 Helix |
| tpep_pickup_datetime | timestamp | yes | Meter engaged |
| tpep_dropoff_datetime | timestamp | yes | Meter disengaged |
| passenger_count | double | | Driver-entered; often null |
| trip_distance | double | yes | Miles reported by taximeter |
| ratecodeid | double | | 1 Standard, 2 JFK, 3 Newark, 4 Nassau/Westchester, 5 Negotiated, 6 Group, 99 Unknown |
| store_and_fwd_flag | text | | Y/N, record held in vehicle memory |
| pulocationid, dolocationid | bigint | yes | TLC taxi zone IDs |
| payment_type | bigint | yes | 0 Flex fare, 1 Card, 2 Cash, 3 No charge, 4 Dispute, 5 Unknown, 6 Voided |
| fare_amount, extra, mta_tax, tip_amount, tolls_amount, improvement_surcharge, congestion_surcharge, airport_fee, total_amount | double | fare_amount, total_amount | USD. Tips are recorded for card trips only; cash tips are not captured. |
| cbd_congestion_fee | double (added by drift) | | From 5 Jan 2025, MTA congestion relief zone toll. Not in the base contract, handled as schema drift. |

## Schema drift detection

Each file's schema is hashed (sorted `name:type` pairs, SHA-256). The hash and a schema version number go in `ops.ingestion_manifest`.

- **New column:** added to `bronze.yellow_trips` automatically, logged as `SCHEMA DRIFT` at WARNING level, recorded in `new_columns`, batch status `loaded_with_drift`. Downstream models only use it once someone adds it to silver deliberately.
- **Missing required column:** batch fails with `failed_schema`, nothing is loaded, and the previous data for that month is untouched.

## Operational behaviour

| Situation | What happens |
|---|---|
| File not yet published / missing | HEAD request returns 403/404. Manifest status `source_missing`, task fails, Airflow retries later and alerts. Bronze is untouched. |
| Same month re-run, file unchanged | SHA-256 matches a prior successful load: landing and loading are skipped, manifest status `skipped_unchanged`. No duplicates. |
| Same month re-run, TLC republished the file | Month is replaced atomically (DELETE for that month plus COPY in one transaction). Manifest records how many rows were replaced. |
| Failure mid-load | Transaction rolls back, so bronze holds either the full old month or the full new month, never a half load. |
| Source adds a column | See schema drift above. |
| Not a Parquet file | Magic-byte check (`PAR1` at both ends) fails, status `failed_schema`. |

## Sampling for small machines

`DEMO_SAMPLE_FRACTION=0.1` loads every 10th row of each month (deterministic, so re-runs are identical). `row_count_source` and `row_count_loaded` are both recorded so totals can be scaled and the limitation is visible. Set it to 1.0 for full data.
