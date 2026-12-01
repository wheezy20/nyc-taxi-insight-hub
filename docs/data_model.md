# Architecture, star schema and data dictionary (Q3, Q4)

## Architecture

```mermaid
flowchart LR
  TLC["NYC TLC website<br/>monthly Parquet + zone CSV"] -->|ingest.py: HEAD, download,<br/>PAR1 + sha256 check| MINIO["MinIO landing<br/>yellow/year=YYYY/month=MM/"]
  MINIO -->|one transaction per month| BRONZE[("bronze<br/>yellow_trips, taxi_zone_lookup")]
  BRONZE --> OPS[("ops<br/>ingestion_manifest,<br/>pipeline_run_signals")]
  BRONZE -->|dbt staging + silver| SILVER[("silver<br/>stg_*, slv_trips<br/>quality flags")]
  SILVER -->|dbt gold| GOLD[("gold<br/>fct_trip + 7 dims")]
  GOLD -->|dbt analytics<br/>publish gate| ANALYTICS[("analytics<br/>trips, metric_catalogue,<br/>freshness, quality, reconciliation")]
  ANALYTICS -->|superset_reader| SUPERSET["Superset<br/>6 dashboards"]
  ANALYTICS -->|ai_reader, read-only| APP["FastAPI assistant<br/>validate, govern, explain"]
  APP <-->|plan + explain only| OLLAMA["Ollama qwen2.5:3b<br/>(host, Apple GPU)"]
  APP -->|REST API drafts| SUPERSET
  AIRFLOW["Airflow DAG<br/>nyc_taxi_monthly_pipeline"] -.orchestrates.-> MINIO & BRONZE & SILVER & GOLD & ANALYTICS
```

## Medallion layers

| Layer | Schema | Built by | Contents | Rule |
|---|---|---|---|---|
| Landing | MinIO `tlc-raw` | `ingest.land_month` | Original Parquet files, JSON manifests | Never modified; sha256 in object metadata |
| Bronze | `bronze` | `ingest.ingest_month` (role `loader`) | Source columns as delivered (names lower-cased) + `_row_id`, `_batch_id`, `_source_file`, `_source_month`, `_source_row_number`, `_ingested_at` | Immutable; a month is only replaced whole, in one transaction |
| Silver | `silver` | dbt `stg_yellow_trips`, `slv_trips` | Typed columns, money as numeric(12,2), duration, speed, 11 quality flags, `primary_issue`, `quality_status` | No record deleted; invalid records flagged |
| Gold | `gold` | dbt | `fct_trip` + `dim_date`, `dim_time`, `dim_zone`, `dim_pickup_zone`, `dim_dropoff_zone`, `dim_payment_type`, `dim_rate_code`, `dim_vendor` | Star schema; surrogate keys; tested relationships |
| Analytics | `analytics` | dbt (publish step) | `trips` (certified), `metric_catalogue`, `monthly_kpis`, `data_freshness`, `quality_summary`, `reconciliation_bronze_silver`, `pipeline_health` | Only schema BI and AI can read; rebuilt only if core tests pass |

## Star schema

Grain of `fct_trip`: **one source taxi trip record** (valid and invalid records are both kept; approved metrics filter `is_valid_trip`).

```mermaid
erDiagram
  FCT_TRIP }o--|| DIM_DATE : date_key
  FCT_TRIP }o--|| DIM_TIME : time_key
  FCT_TRIP }o--|| DIM_PICKUP_ZONE : pickup_zone_key
  FCT_TRIP }o--|| DIM_DROPOFF_ZONE : dropoff_zone_key
  FCT_TRIP }o--|| DIM_PAYMENT_TYPE : payment_type_key
  FCT_TRIP }o--|| DIM_RATE_CODE : rate_code_key
  FCT_TRIP }o--|| DIM_VENDOR : vendor_key
  FCT_TRIP {
    text trip_key PK "md5(source_row_id)"
    text source_row_id "degenerate key to bronze"
    uuid source_batch_id
    date source_month
    int date_key FK
    int time_key FK
    int pickup_zone_key FK
    int dropoff_zone_key FK
    int payment_type_key FK
    int rate_code_key FK
    int vendor_key FK
    numeric trip_distance_mi
    numeric duration_min
    numeric total_amount
    numeric sample_weight
    bool is_airport_trip
    text quality_status
    bool is_valid_trip
  }
  DIM_DATE { int date_key PK
    date full_date
    text day_type "Weekday, Weekend, Holiday"
    bool is_holiday }
  DIM_TIME { int time_key PK
    text day_part "AM peak, Midday, PM peak, Evening, Late night" }
  DIM_PICKUP_ZONE { int pickup_zone_key PK
    text pickup_borough
    text pickup_area_group }
  DIM_DROPOFF_ZONE { int dropoff_zone_key PK
    text dropoff_borough }
  DIM_PAYMENT_TYPE { int payment_type_key PK
    bool tips_recorded }
  DIM_RATE_CODE { int rate_code_key PK
    bool is_airport_rate }
  DIM_VENDOR { int vendor_key PK }
```

`dim_pickup_zone` and `dim_dropoff_zone` are **role-playing views** of one conformed `dim_zone`. Extensions with justified value: `dim_vendor` (data-quality analysis by vendor, Dashboard 5), holiday calendar and `day_type` in `dim_date` (Dashboard 2), `day_part` service periods in `dim_time` (capacity planning), `area_group` in `dim_zone` (airport / Manhattan core / outer borough mix, Dashboard 6).

## Incremental strategy and refreshes

* `slv_trips` and `fct_trip` are incremental, `delete+insert` on `source_month`: only months whose bronze batch is newer than what the model holds are rebuilt, and a re-ingested month replaces the old one whole. Tested: a re-run with no new data inserts 0 rows; re-ingesting February rebuilds exactly that month with no duplicate keys.
* **Full refresh** (`dbt build --full-refresh`) when a silver rule or threshold changes, a key mapping changes, the sample fraction changes, or a column is added to the fact.
* Indexes: `fct_trip(trip_key unique, date_key, pickup_zone_key, source_month)`, `slv_trips(source_month, quality_status)`, `analytics.trips(pickup_date, pickup_borough, source_month)`, `dim_date(date_key unique)`, `dim_zone(zone_key unique)`.

## dbt tests (77) and macros

* Uniqueness and not-null on every key; `accepted_values` on quality_status, payment_type_key and the reconciliation flag; `relationships` from every fact foreign key to its dimension.
* Business assertions: valid trips have `total_amount >= 0` and `0 < duration_min <= 180` (custom generic test `expression_is_true`); `assert_valid_trips_have_dropoff_after_pickup`; `assert_no_rows_lost_bronze_to_gold`; `assert_latest_month_quality_threshold` (warn below 90% valid); `assert_derived_models_match_governed_kpis` (the derived analytics models `zone_growth`, `demand_vs_baseline`, `exclusion_impact` add up exactly to `monthly_kpis`).
* Source freshness on `bronze.yellow_trips._ingested_at` (warn 35 days, error 70 days).
* Macros: `money()` (one monetary typing rule for 10 columns), `surrogate_key()` (stable md5 keys), `safe_divide()`, `generate_schema_name()` (exact medallion schema names to match the roles), `governed_metric()` (reads a metric's `formula_sql` from the `metric_catalogue` seed at run time, so derived analytics models reuse the governed formula byte for byte), and the generic test `expression_is_true`.

## Data dictionary: analytics.trips (certified dataset)

| Column | Type | Description |
|---|---|---|
| trip_key | text | Surrogate key, md5 of source_row_id |
| pickup_date / pickup_week / pickup_month / pickup_year | date / int | Pickup calendar attributes (week starts Monday) |
| day_name, day_type, is_holiday, holiday_name | text / bool | Weekday, Weekend or Holiday (US federal + election day + NYE in window) |
| pickup_hour, hour_label, day_part, is_peak | int / text / bool | Hour 0 to 23; service period; peak = 06 to 09 and 16 to 19 |
| pickup_hour_ts, pickup_at, dropoff_at | timestamp | Meter on (pickup) and off (drop-off), local NYC time as supplied |
| pickup_borough, pickup_zone, pickup_area_group | text | TLC zone attributes; area_group = Airport, Manhattan core, Outer borough, Unknown |
| dropoff_borough, dropoff_zone, dropoff_area_group | text | Same for drop-off |
| route | text | "Pickup zone to Drop-off zone" |
| payment_type_name, is_card | text / bool | Credit card, Cash, No charge, Dispute, Unknown, Voided trip, Flex fare |
| rate_code_name | text | Standard rate, JFK, Newark, Nassau or Westchester, Negotiated fare, Group ride, Unknown |
| vendor_name | text | Technology provider that supplied the record |
| passenger_count | int | Driver-entered; often null |
| trip_distance_mi | numeric | Taximeter miles |
| duration_min, speed_mph | numeric | Derived: drop-off minus pickup; distance / duration |
| fare_amount, extra_amount, mta_tax, tip_amount, tolls_amount, improvement_surcharge, congestion_surcharge, airport_fee, cbd_congestion_fee, total_amount | numeric(12,2) | USD. Nulls in fee columns treated as 0. Tips: card only |
| fare_band, distance_band | text | Under $10, $10 to 20, $20 to 40, $40+; Short (<2 mi), Medium (2 to 10), Long (>10) |
| is_airport_trip | bool | Touches JFK, LGA or EWR zones, or airport rate code |
| sample_weight | numeric | 1 / sample fraction of the ingestion batch (10 in this release) |
| is_valid_trip, quality_status, primary_issue | bool / text | Silver quality outcome (see docs/data_quality.md) |
| source_month, source_batch_id, source_row_id | date / uuid / text | Lineage back to bronze and the ingestion manifest |
