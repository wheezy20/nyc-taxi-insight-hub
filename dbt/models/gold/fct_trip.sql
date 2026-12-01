{{ config(
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='source_month',
    indexes=[{'columns': ['trip_key'], 'unique': True}, {'columns': ['date_key']},
             {'columns': ['pickup_zone_key']}, {'columns': ['source_month']}]
) }}
-- Grain: one row per source taxi trip record (valid AND invalid kept; filter on is_valid_trip).
-- Full refresh needed when: a business rule in silver changes, a dimension key mapping changes,
-- or the sampling fraction changes (dbt build --full-refresh).

with s as (
    select * from {{ ref('slv_trips') }}
    {% if is_incremental() %}
    where source_month in (
        select distinct source_month from {{ ref('slv_trips') }}
        where ingested_at > (select coalesce(max(ingested_at), '1900-01-01') from {{ this }})
    )
    {% endif %}
),
weights as (
    select batch_id, 1.0 / nullif(sample_fraction, 0) as sample_weight
    from {{ source('ops', 'ingestion_manifest') }}
)

select
    {{ surrogate_key(['s.source_row_id']) }}                                  as trip_key,
    -- degenerate / technical identifiers for lineage back to bronze
    s.source_row_id,
    s.source_batch_id,
    s.source_month,
    s.source_file,
    s.ingested_at,
    -- foreign keys
    to_char(s.pickup_at, 'YYYYMMDD')::int                                    as date_key,
    extract(hour from s.pickup_at)::int                                      as time_key,
    coalesce(s.pickup_location_id, 264)                                      as pickup_zone_key,
    coalesce(s.dropoff_location_id, 264)                                     as dropoff_zone_key,
    case when s.payment_type between 0 and 6 then s.payment_type else 5 end  as payment_type_key,
    case when s.rate_code_id in (1,2,3,4,5,6) then s.rate_code_id else 99 end as rate_code_key,
    case when s.vendor_id in (1,2,6,7) then s.vendor_id else -1 end          as vendor_key,
    -- timestamps
    s.pickup_at,
    s.dropoff_at,
    date_trunc('hour', s.pickup_at)                                          as pickup_hour_ts,
    -- measures
    s.passenger_count,
    s.trip_distance_mi,
    round(s.duration_min::numeric, 2)                                        as duration_min,
    round(s.speed_mph::numeric, 2)                                           as speed_mph,
    s.fare_amount, s.extra_amount, s.mta_tax, s.tip_amount, s.tolls_amount,
    s.improvement_surcharge, s.congestion_surcharge, s.airport_fee, s.cbd_congestion_fee,
    s.total_amount,
    coalesce(w.sample_weight, 1.0)                                           as sample_weight,
    (s.pickup_location_id in ({{ var('airport_zone_ids') | join(', ') }})
     or s.dropoff_location_id in ({{ var('airport_zone_ids') | join(', ') }})
     or s.rate_code_id in (2, 3))                                            as is_airport_trip,
    -- quality
    s.quality_status,
    s.quality_status <> 'invalid'                                            as is_valid_trip,
    s.primary_issue
from s
left join weights w on w.batch_id = s.source_batch_id
