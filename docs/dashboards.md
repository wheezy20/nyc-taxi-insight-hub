# Dashboard guide (Q7, Q13)

Built as code by `infra/superset/setup_superset.py` (idempotent). All charts use the certified dataset `analytics.trips` and governed metrics loaded from `analytics.metric_catalogue`, except Dashboard 5's reconciliation, quality and pipeline-health tables, which use their own certified analytics models.

**Access:** Superset's database connection uses `superset_reader` (analytics schema only, read-only). Datasets and metrics carry certification (owner + details); metric descriptions show formula, filters, grains, owner and proxy status as tooltips.

**Every dashboard has:** a header naming its strategic question and the metrics used; native filters for date range, pickup borough, day type and payment type; cross-filtering (click a bar or slice); a **last refreshed** table from `analytics.data_freshness`; a "So what?" insight and recommended next question generated from governed metrics when the dashboard was built.

**Drill-down path (Q7.3):** Executive Pulse, "Trips by borough by month", click a borough (cross-filters the page), right-click a bar, **Drill by** pickup zone, then **Drill to detail** to see individual trips with their quality status and source batch. Drill to detail and Drill by are enabled in `superset_config.py`.

| # | Dashboard | Strategic question | Charts | Governed metrics |
|---|---|---|---|---|
| 1 | Executive Pulse | Are trips and revenue healthy? | KPI tiles; weekly trips; weekly revenue; monthly driver table (trips, revenue, fare, distance, congestion fee, valid rate); trips by borough by month | trips, total_revenue, avg_fare, avg_distance, congestion_fee_revenue, valid_trip_rate |
| 2 | Demand Rhythm | When should capacity increase? | Trips by hour, one line per weekday (replaced a heatmap that rendered empty in Superset 4.1.1); service period by day type; trips per active hour by hour and borough; airport vs city by hour; weekly trips by day type (holidays, seasonality) | trips, trips_per_active_hour, airport_trips |
| 3 | Geography and Routes | Where is value moving? | Top pickup zones; top routes; trips by borough; demand mix (airport / Manhattan core / outer); airport destinations; longest-duration zones by period | trips, total_revenue, avg_fare, revenue_per_mile, avg_duration, airport_trips |
| 4 | Fare, Payment, Customer | What is changing in trip economics? | Avg fare and tip over time; tip rate by fare band; payment mix; tip rate by trip length; rate-code economics; congestion fee by week | avg_fare, avg_tip, tip_rate, trips, avg_distance, avg_duration, revenue_per_mile, congestion_fee_revenue |
| 5 | Service Efficiency and Anomalies | Where should leaders look closer? | Bronze/silver/gold reconciliation; exclusions by reason; valid-trip rate by vendor; slowest routes; Airflow pipeline-health signals; decision-pause rule | valid_trip_rate, avg_duration, avg_distance, trips (+ reconciliation, quality_summary, pipeline_health) |
| 6 | City and Airport Strategy | What action next? | Airport trips by hour for weekday, weekend and holiday; area mix over time; low-volume zones (demand proxy); estimated CO2 by borough; top three actions | airport_trips, trips, total_revenue, revenue_per_mile, est_co2_kg |

Rebuild after new data: `docker compose exec superset python /app/setup_superset.py`.
