-- Zone growth (Dashboards 3 and 6): governed trips and revenue per pickup and drop-off zone,
-- latest three loaded months vs the three months before them. Formulas come from
-- analytics.metric_catalogue via the governed_metric macro, never re-typed here.
-- Caveat: Oct-Dec vs Jan-Mar includes winter seasonality and the 5 Jan 2025 congestion fee,
-- so read growth relative to other zones, not as an absolute trend.
with bounds as (
    select max(pickup_month) as last_month
    from {{ ref('trips') }} where is_valid_trip
),
periods as (
    select t.*,
           case when t.pickup_month >  b.last_month - interval '3 months' then 'recent'
                when t.pickup_month >  b.last_month - interval '6 months' then 'prior' end as period
    from {{ ref('trips') }} t cross join bounds b
),
by_zone as (
    select 'pickup' as zone_role, pickup_borough as borough, pickup_zone as zone, period,
           {{ governed_metric('trips') }}            as trips,
           {{ governed_metric('total_revenue') }}    as total_revenue,
           {{ governed_metric('revenue_per_mile') }} as revenue_per_mile,
           count(*) filter (where is_valid_trip)    as sampled_valid_records
    from periods where period is not null group by 1, 2, 3, 4
    union all
    select 'dropoff', dropoff_borough, dropoff_zone, period,
           {{ governed_metric('trips') }},
           {{ governed_metric('total_revenue') }},
           {{ governed_metric('revenue_per_mile') }},
           count(*) filter (where is_valid_trip)
    from periods where period is not null group by 1, 2, 3, 4
),
wide as (
    select zone_role, borough, zone,
           coalesce(round(max(trips) filter (where period = 'prior'), 0), 0)   as trips_prior,
           coalesce(round(max(trips) filter (where period = 'recent'), 0), 0)  as trips_recent,
           coalesce(max(total_revenue) filter (where period = 'prior'), 0)     as revenue_prior,
           coalesce(max(total_revenue) filter (where period = 'recent'), 0)    as revenue_recent,
           max(revenue_per_mile) filter (where period = 'prior')               as revenue_per_mile_prior,
           max(revenue_per_mile) filter (where period = 'recent')              as revenue_per_mile_recent,
           coalesce(min(sampled_valid_records) filter (where period in ('prior', 'recent')), 0) as min_sampled_records,
           count(distinct period)                                              as periods_present
    from by_zone group by 1, 2, 3
)
select
    zone_role || '|' || borough || '|' || zone                                  as zone_growth_key,
    zone_role, borough, zone,
    (select to_char(last_month - interval '5 months', 'Mon YYYY') || ' to ' ||
            to_char(last_month - interval '3 months', 'Mon YYYY') from bounds)  as prior_period,
    (select to_char(last_month - interval '2 months', 'Mon YYYY') || ' to ' ||
            to_char(last_month, 'Mon YYYY') from bounds)                         as recent_period,
    trips_prior, trips_recent,
    trips_recent - trips_prior                                                   as trips_change,
    round(100.0 * {{ safe_divide('trips_recent - trips_prior', 'trips_prior') }}, 1)        as trips_change_pct,
    round(revenue_prior::numeric, 2)                                             as revenue_prior,
    round(revenue_recent::numeric, 2)                                            as revenue_recent,
    round(100.0 * {{ safe_divide('revenue_recent - revenue_prior', 'revenue_prior') }}, 1)  as revenue_change_pct,
    round(revenue_per_mile_prior::numeric, 2)                                    as revenue_per_mile_prior,
    round(revenue_per_mile_recent::numeric, 2)                                   as revenue_per_mile_recent,
    -- trips growth minus revenue growth (percentage points): > 0 means demand grew faster than revenue
    round(100.0 * {{ safe_divide('trips_recent - trips_prior', 'trips_prior') }}
        - 100.0 * {{ safe_divide('revenue_recent - revenue_prior', 'revenue_prior') }}, 1)   as growth_gap_pts,
    min_sampled_records,
    -- at least 100 sampled valid records in each period: smaller zones are too noisy to rank
    (periods_present = 2 and min_sampled_records >= 100)                         as meets_min_sample
from wide
