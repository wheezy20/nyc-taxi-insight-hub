# Dashboard guide (Q7, Q13)

Built as code by `infra/superset/setup_superset.py` (idempotent). All charts use the certified dataset `analytics.trips` and governed metrics loaded from `analytics.metric_catalogue`, except Dashboard 5's reconciliation, quality and pipeline-health tables, which use their own certified analytics models, and four derived analytics models (`zone_growth`, `demand_vs_baseline`, `month_quality_gate`, `exclusion_impact`). These derived models take their governed formulas straight from `analytics.metric_catalogue` through the dbt macro `governed_metric`, so the formulas are never re-typed. The singular test `assert_derived_models_match_governed_kpis` checks that they add up to `monthly_kpis` exactly.

**Access:** Superset's database connection uses `superset_reader` (analytics schema only, read-only). Datasets and metrics carry certification (owner + details); metric descriptions show formula, filters, grains, owner and proxy status as tooltips.

**Every dashboard has:** a header naming its strategic question and the metrics used; native filters for date range, pickup borough, day type and payment type; cross-filtering (click a bar or slice); a **last refreshed** table from `analytics.data_freshness`; a "So what?" insight and recommended next question generated from governed metrics when the dashboard was built.

**Drill-down path (Q7.3):** Executive Pulse, "Trips by borough by month", click a borough (cross-filters the page), right-click a bar, **Drill by** pickup zone, then **Drill to detail** to see individual trips with their quality status and source batch. Drill to detail and Drill by are enabled in `superset_config.py`.

| # | Dashboard | Strategic question | Charts | Governed metrics |
|---|---|---|---|---|
| 1 | Executive Pulse | Are trips and revenue healthy? | KPI tiles; weekly trips; weekly revenue; monthly driver table (trips, revenue, fare, distance, congestion fee, valid rate); trips by borough by month; **valid-trip rate by week**; **borough contribution to the latest month-on-month change**; **before vs after quality exclusions** | trips, total_revenue, avg_fare, avg_distance, congestion_fee_revenue, valid_trip_rate (+ exclusion_impact) |
| 2 | Demand Rhythm | When should capacity increase? | Trips by hour, one line per weekday (replaced a heatmap that rendered empty in Superset 4.1.1); service period by day type; trips per active hour by hour and borough; airport vs city by hour; weekly trips by day type (holidays, seasonality); **monthly trips vs prior-three-month baseline**; **falling-demand weeks vs prior-four-week baseline** | trips, trips_per_active_hour, airport_trips (+ demand_vs_baseline) |
| 3 | Geography and Routes | Where is value moving? | Top pickup zones; top routes; trips by borough; demand mix (airport / Manhattan core / outer); airport destinations; longest-duration zones by period; **fastest-growing and fastest-declining drop-off zones**; **top routes by service period**; **high-revenue low-volume routes**; **high-volume low revenue-per-mile routes**; **average duration and distance by hour of day for the six busiest pickup zones** | trips, total_revenue, avg_fare, revenue_per_mile, avg_duration, avg_distance, airport_trips (+ zone_growth) |
| 4 | Fare, Payment, Customer | What is changing in trip economics? | Avg fare and tip over time; tip rate by fare band; payment mix; tip rate by trip length; rate-code economics; congestion fee by week; **tip rate by hour**; **tip rate by pickup borough**; **short vs long trips by payment type**; **payment type volume, fare, distance, duration** | avg_fare, avg_tip, tip_rate, trips, avg_distance, avg_duration, revenue_per_mile, congestion_fee_revenue |
| 5 | Service Efficiency and Anomalies | Where should leaders look closer? | Bronze/silver/gold reconciliation; exclusions by reason; valid-trip rate by vendor; slowest routes; Airflow pipeline-health signals; decision-pause rule; **valid-trip rate by pickup borough, by payment type and by month**; **month quality gate (batch row-count change per day and pause decision)** | valid_trip_rate, avg_duration, avg_distance, trips (+ reconciliation, quality_summary, pipeline_health, month_quality_gate) |
| 6 | City and Airport Strategy | What action next? | Airport trips by hour for weekday, weekend and holiday; area mix over time; low-volume zones (demand proxy); estimated CO2 by borough; **zones where demand grew faster than revenue**; **evidence-backed action plan (three actions, each with its evidence and a follow-up analysis)** | airport_trips, trips, total_revenue, revenue_per_mile, est_co2_kg, valid_trip_rate, trips_per_active_hour (+ zone_growth, demand_vs_baseline) |

## Sub-question coverage

Charts in **bold** in the table above were added on 1 Dec 2026 to close gaps found by the audit. Each sub-question maps to the chart that answers it:

| Dashboard | Sub-question | Chart(s) |
|---|---|---|
| 1 | Weekly and monthly trends for trips and revenue | Weekly trips; Weekly revenue; What drives revenue: monthly components |
| 1 | Valid-trip rate trend | Valid-trip rate by week (data-quality trend); monthly column in the drivers table |
| 1 | Borough contribution to change | Borough contribution to change: latest vs prior month (+ the contribution percentages in "So what?") |
| 1 | Metrics before vs after excluding invalid / suspicious records | Before vs after quality exclusions (all records, governed, valid-only) |
| 1 | Latest-month completeness | Last refreshed table (`latest_month_completeness`), on every dashboard |
| 2 | Unusual seasonality vs a prior-three-month baseline | Monthly trips vs prior-three-month baseline |
| 2 | Morning, evening and late-night peaks | Trips by hour, one line per day of week; Trips by service period and day type (Late night, AM peak, Midday, PM peak, Evening) |
| 2 | Falling-demand periods | Falling-demand weeks: trips vs prior-four-week baseline; Weekly trips by day type |
| 3 | Fastest-growing and declining drop-off zones | Fastest-growing / Fastest-declining drop-off zones (min 100 sampled valid trips per period) |
| 3 | Routes by time period | Top routes by service period; Slowest routes (Dashboard 5) |
| 3 | High-revenue low-volume and high-volume low-revenue-per-mile routes | High-revenue, low-volume routes; High-volume, low revenue-per-mile routes |
| 3 | Average duration and distance by zone, controlling for hour of day | Average duration / Average distance by hour of day, six busiest pickup zones; Zone and period with longest average duration |
| 4 | Tip rate by fare band, hour, borough, payment type | Tip rate by fare band; Tip rate by hour of day; Tip rate by pickup borough; Payment type table. Tip rate exists for card only: cash tips are not recorded (disclosed limitation) |
| 4 | Short vs long trips by payment and tipping | Short vs long trips by payment type; Tip rate by trip length |
| 4 | Rate codes by fare, distance and duration | Rate codes: fare, distance, duration |
| 5 | Rejected rate by vendor, borough, payment type, month | Valid-trip rate by vendor and month; by pickup borough; by payment type; by month; reconciliation `invalid_pct` |
| 5 | Unexpected batch row-count changes | Month quality gate (loaded rows per day vs prior month, alert above 25%); Pipeline health `volume_vs_prior_pct` |
| 5 | Decisions to pause | Month quality gate `decision` column (PAUSE / REVIEW / OK) + the rule in "So what?" |
| 6 | Zones with demand growth but weak revenue growth | Zones where demand grew faster than revenue |
| 6 | Three evidence-backed actions, each with a follow-up analysis | Action plan panel (numbers computed from governed metrics at build time) |

Comparisons by zone use the latest three loaded months against the three before (Jan to Mar 2025 vs Oct to Dec 2024). Winter seasonality and the 5 Jan 2025 congestion fee affect both periods, so treat these as relative rankings, not trends.

**Audit:** `docker compose exec -T superset python - < infra/superset/audit_dashboards.py` lists every chart on the six dashboards and fails any chart whose data API call errors, returns no rows, or returns a NULL series. The 1 Dec 2026 run checked 61 charts with 0 failures.

Rebuild after new data: `docker compose exec superset python /app/setup_superset.py`, then `docker compose exec -T superset python - < infra/superset/setup_rls.py` so the row-level-security role can read any new datasets.
