-- Demand vs baseline (Dashboard 2): unusual seasonality and falling-demand periods.
--   month grain: governed trips vs the average of the previous three months
--   week grain : governed trips vs the average of the previous four complete weeks
-- Only complete weeks (7 days with trips inside the loaded window) are kept, so the partial
-- first and last weeks do not show as false drops. Trips use the catalogue formula.
with monthly as (
    select 'month' as period_grain, pickup_month as period_start,
           {{ governed_metric('trips') }} as trips,
           count(distinct pickup_date) filter (where is_valid_trip) as days_with_trips
    from {{ ref('trips') }} group by 2
),
weekly as (
    select 'week' as period_grain, pickup_week as period_start,
           {{ governed_metric('trips') }} as trips,
           count(distinct pickup_date) filter (where is_valid_trip) as days_with_trips
    from {{ ref('trips') }} group by 2
),
win as (
    select min(pickup_month) as first_month, max(pickup_month) + interval '1 month' as end_excl
    from {{ ref('trips') }} where is_valid_trip
),
complete_weeks as (
    select w.* from weekly w cross join win
    where w.period_start >= win.first_month and w.period_start + interval '7 days' <= win.end_excl
      and w.days_with_trips = 7
),
monthly_in_window as (
    select m.* from monthly m cross join win
    where m.period_start >= win.first_month and m.period_start < win.end_excl
),
series as (
    select m.*,
           avg(trips) over (order by period_start rows between 3 preceding and 1 preceding)   as baseline_trips,
           count(*)   over (order by period_start rows between 3 preceding and 1 preceding)   as baseline_periods,
           lag(trips) over (order by period_start)                                            as prior_period_trips
    from monthly_in_window m
    union all
    select w.*,
           avg(trips) over (order by period_start rows between 4 preceding and 1 preceding),
           count(*)   over (order by period_start rows between 4 preceding and 1 preceding),
           lag(trips) over (order by period_start)
    from complete_weeks w
)
select
    period_grain || '|' || period_start::date                                   as period_key,
    period_grain,
    period_start::date                                                          as period_start,
    days_with_trips,
    round(trips, 0)                                                             as trips,
    round(baseline_trips::numeric, 0)                                           as baseline_trips,
    case when period_grain = 'month' then 3 else 4 end                          as baseline_periods_required,
    baseline_periods,
    round(100.0 * {{ safe_divide('trips - baseline_trips', 'baseline_trips') }}, 1)          as vs_baseline_pct,
    round(100.0 * {{ safe_divide('trips - prior_period_trips', 'prior_period_trips') }}, 1)  as vs_prior_period_pct,
    case
        when baseline_periods < case when period_grain = 'month' then 3 else 4 end then 'No full baseline'
        when trips > baseline_trips * 1.10 then 'Above baseline (>+10%)'
        when trips < baseline_trips * 0.90 then 'Below baseline (<-10%)'
        else 'Within +/-10%'
    end                                                                         as baseline_signal,
    (prior_period_trips is not null and trips < prior_period_trips)             as is_falling_vs_prior
from series
