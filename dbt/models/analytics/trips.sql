{{ config(indexes=[{'columns': ['pickup_date']}, {'columns': ['pickup_borough']}, {'columns': ['source_month']}]) }}
-- CERTIFIED dataset for BI and the AI assistant: star schema pre-joined, business names only.
-- All governed metrics in analytics.metric_catalogue are expressions over this table.
select
    f.trip_key,
    d.full_date                     as pickup_date,
    d.week_start                    as pickup_week,
    d.month_start                   as pickup_month,
    d.year                          as pickup_year,
    d.day_name,
    d.day_type,
    d.is_holiday,
    d.holiday_name,
    f.time_key                      as pickup_hour,
    t.hour_label,
    t.day_part,
    t.is_peak,
    f.pickup_hour_ts,
    f.pickup_at,
    f.dropoff_at,
    pz.pickup_borough,
    pz.pickup_zone,
    pz.pickup_area_group,
    dz.dropoff_borough,
    dz.dropoff_zone,
    dz.dropoff_area_group,
    pz.pickup_zone || ' to ' || dz.dropoff_zone      as route,
    pt.payment_type_name,
    pt.is_card,
    rc.rate_code_name,
    v.vendor_name,
    f.passenger_count,
    f.trip_distance_mi,
    f.duration_min,
    f.speed_mph,
    f.fare_amount, f.extra_amount, f.mta_tax, f.tip_amount, f.tolls_amount,
    f.improvement_surcharge, f.congestion_surcharge, f.airport_fee, f.cbd_congestion_fee,
    f.total_amount,
    case when f.fare_amount < 10 then '1. Under $10'
         when f.fare_amount < 20 then '2. $10-20'
         when f.fare_amount < 40 then '3. $20-40'
         else '4. $40+' end                           as fare_band,
    case when f.trip_distance_mi < 2 then 'Short (<2 mi)'
         when f.trip_distance_mi <= 10 then 'Medium (2-10 mi)'
         else 'Long (>10 mi)' end                     as distance_band,
    f.is_airport_trip,
    f.sample_weight,
    f.is_valid_trip,
    f.quality_status,
    f.primary_issue,
    f.source_month,
    f.source_batch_id,
    f.source_row_id
from {{ ref('fct_trip') }} f
join {{ ref('dim_date') }}          d  on d.date_key = f.date_key
join {{ ref('dim_time') }}          t  on t.time_key = f.time_key
join {{ ref('dim_pickup_zone') }}   pz on pz.pickup_zone_key = f.pickup_zone_key
join {{ ref('dim_dropoff_zone') }}  dz on dz.dropoff_zone_key = f.dropoff_zone_key
join {{ ref('dim_payment_type') }}  pt on pt.payment_type_key = f.payment_type_key
join {{ ref('dim_rate_code') }}     rc on rc.rate_code_key = f.rate_code_key
join {{ ref('dim_vendor') }}        v  on v.vendor_key = f.vendor_key
