-- Fails if the derived analytics models disagree with the governed reference values in monthly_kpis
-- (governed trips over the window must be identical however the rows are grouped).
with k as (select sum(trips) as trips, sum(total_revenue) as revenue from {{ ref('monthly_kpis') }}),
e as (select sum(trips_governed) as trips, sum(revenue_governed) as revenue from {{ ref('exclusion_impact') }}),
z as (select sum(trips_prior + trips_recent) as trips, sum(revenue_prior + revenue_recent) as revenue
      from {{ ref('zone_growth') }} where zone_role = 'pickup'),
zk as (select sum(trips) as trips, sum(total_revenue) as revenue from {{ ref('monthly_kpis') }}
       where pickup_month > (select max(pickup_month) from {{ ref('monthly_kpis') }} where trips > 0) - interval '6 months'),
m as (select sum(d.trips) as trips from {{ ref('demand_vs_baseline') }} d where period_grain = 'month')
select 'exclusion_impact' as model, e.trips, k.trips as expected from e, k where abs(e.trips - k.trips) > 1 or abs(e.revenue - k.revenue) > 1
union all
select 'zone_growth', z.trips, zk.trips from z, zk where abs(z.trips - zk.trips) > 1 or abs(z.revenue - zk.revenue) > 1
union all
select 'demand_vs_baseline', m.trips, k.trips from m, k where abs(m.trips - k.trips) > 1
