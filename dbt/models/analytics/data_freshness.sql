-- "Last refreshed" banner for dashboards and provenance for AI answers.
with m as (
    select max(finished_at) as last_ingested_at,
           max(source_month) filter (where status in ('loaded','loaded_with_drift','skipped_unchanged')) as latest_source_month
    from {{ source('ops', 'ingestion_manifest') }} where dataset = 'yellow_tripdata'
),
latest as (
    select count(distinct pickup_date) as days_with_trips
    from {{ ref('trips') }}, m
    where pickup_month = m.latest_source_month and is_valid_trip
)
select
    now()                                                          as last_refreshed_at,
    m.last_ingested_at,
    m.latest_source_month,
    (select min(pickup_date) from {{ ref('trips') }} where is_valid_trip)   as data_start_date,
    (select max(pickup_date) from {{ ref('trips') }} where is_valid_trip)   as data_end_date,
    latest.days_with_trips,
    extract(day from (m.latest_source_month + interval '1 month - 1 day'))::int as days_in_latest_month,
    round(latest.days_with_trips::numeric
          / extract(day from (m.latest_source_month + interval '1 month - 1 day')), 3) as latest_month_completeness
from m cross join latest
