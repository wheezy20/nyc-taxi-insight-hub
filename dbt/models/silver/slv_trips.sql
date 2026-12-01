{{ config(
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='source_month',
    indexes=[{'columns': ['source_month']}, {'columns': ['quality_status']}]
) }}
-- Silver: typed, cleaned trips with quality flags.
-- POLICY: no record is deleted. Hard defects make quality_status = 'invalid' (excluded from
-- approved metrics); soft defects = 'suspicious' (kept in metrics, visible on the DQ dashboard).
-- Incremental: only source months whose bronze batch is newer than what silver holds are rebuilt;
-- delete+insert on source_month replaces a re-ingested month as a whole.

with src as (
    select * from {{ ref('stg_yellow_trips') }}
    {% if is_incremental() %}
    where source_month in (
        select distinct source_month from {{ ref('stg_yellow_trips') }}
        where ingested_at > (select coalesce(max(ingested_at), '1900-01-01') from {{ this }})
    )
    {% endif %}
),

derived as (
    select
        *,
        extract(epoch from (dropoff_at - pickup_at)) / 60.0 as duration_min,
        -- Duplicate rule: same vendor, timestamps, zones, distance and total within a source month.
        -- First occurrence (lowest source_row_id) is kept as the original; later ones flagged.
        row_number() over (
            partition by source_month, vendor_id, pickup_at, dropoff_at,
                         pickup_location_id, dropoff_location_id, trip_distance_mi, total_amount
            order by source_row_id
        ) as duplicate_rank
    from src
),

flagged as (
    select
        *,
        case when duration_min > 0 then trip_distance_mi / (duration_min / 60.0) end as speed_mph,
        -- hard defects
        (dropoff_at <= pickup_at)                                                     as flag_pickup_after_dropoff,
        (least(fare_amount, extra_amount, mta_tax, tip_amount, tolls_amount, improvement_surcharge,
               congestion_surcharge, airport_fee, cbd_congestion_fee, total_amount) < 0) as flag_negative_amount,
        (duration_min > {{ var('max_trip_minutes') }})                                as flag_unrealistic_duration,
        (trip_distance_mi > {{ var('max_distance_miles') }})                          as flag_implausible_distance,
        (date_trunc('month', pickup_at)::date <> source_month)                        as flag_out_of_period,
        (duplicate_rank > 1)                                                          as flag_duplicate,
        -- soft defects
        (trip_distance_mi <= 0)                                                       as flag_zero_distance,
        (pickup_location_id is null or dropoff_location_id is null
            or pickup_location_id in (264, 265) or dropoff_location_id in (264, 265)) as flag_unknown_zone,
        (payment_type is null or payment_type not between 0 and 6)                    as flag_unknown_payment,
        (rate_code_id is null or rate_code_id not in (1, 2, 3, 4, 5, 6))              as flag_unknown_rate_code
    from derived
),

speed as (
    select *, coalesce(speed_mph > {{ var('max_speed_mph') }}, false) as flag_implausible_speed
    from flagged
)

select
    *,
    case
        when flag_pickup_after_dropoff then 'pickup_after_dropoff'
        when flag_negative_amount      then 'negative_amount'
        when flag_duplicate            then 'duplicate'
        when flag_out_of_period        then 'out_of_period'
        when flag_unrealistic_duration then 'unrealistic_duration'
        when flag_implausible_distance then 'implausible_distance'
        when flag_implausible_speed    then 'implausible_speed'
        when flag_unknown_zone         then 'unknown_zone'
        when flag_zero_distance        then 'zero_distance'
        when flag_unknown_payment      then 'unknown_payment'
        when flag_unknown_rate_code    then 'unknown_rate_code'
    end as primary_issue,
    case
        when flag_pickup_after_dropoff or flag_negative_amount or flag_duplicate or flag_out_of_period
             or flag_unrealistic_duration or flag_implausible_distance or flag_implausible_speed
            then 'invalid'
        when flag_unknown_zone or flag_zero_distance or flag_unknown_payment or flag_unknown_rate_code
            then 'suspicious'
        else 'valid'
    end as quality_status
from speed
