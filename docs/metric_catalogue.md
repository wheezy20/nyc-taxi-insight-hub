# Metric catalogue (Q6)

Source of truth: `dbt/seeds/metric_catalogue.csv`, published as **analytics.metric_catalogue**. The same formulas are:

1. declared as dbt Semantic Layer / MetricFlow metrics in `dbt/models/semantic/_semantic.yml` (validated by `dbt parse`),
2. loaded into the certified Superset dataset `analytics.trips` by `infra/superset/setup_superset.py` (read from the table, not retyped),
3. used by the AI assistant, which compiles answers from `formula_sql` (`app/query.py`).

All formulas run over `analytics.trips`, one row per sampled trip. `sample_weight` (= 1 / sample fraction = 10) scales volumes and money to full-population estimates; averages and ratios are unaffected. Unless stated, only **valid** trips (`is_valid_trip`) count.

**Semantic Layer limitation and fallback (Q6.3).** dbt Core parses and validates the MetricFlow definitions, but querying them needs `dbt-metricflow` or dbt Cloud, and Superset has no native MetricFlow connector. Fallback: the catalogue table plus the certified Superset dataset are the governed layer, and the assistant reads the same table. One formula, three consumers.

| Metric | Label | Formula (SQL over analytics.trips) | Unit | Filters / exclusions | Time grains | Dimensions | Owner | Proxy |
|---|---|---|---|---|---|---|---|---|
| `trips` | Trips | `SUM(CASE WHEN is_valid_trip THEN sample_weight ELSE 0 END)` | trips | valid trips only | day,week,month | date,hour,day_type,borough,zone,route,payment_type,rate_code,vendor | Operations analytics lead | no |
| `total_revenue` | Total revenue | `SUM(CASE WHEN is_valid_trip THEN total_amount * sample_weight ELSE 0 END)` | USD | valid trips only; includes tolls and all fees | day,week,month | date,hour,day_type,borough,zone,route,payment_type,rate_code | Commercial analytics lead | no |
| `avg_fare` | Average fare | `AVG(CASE WHEN is_valid_trip THEN fare_amount END)` | USD | valid trips only | day,week,month | date,hour,borough,zone,route,payment_type,rate_code,fare_band | Commercial analytics lead | no |
| `avg_tip` | Average tip (card) | `AVG(CASE WHEN is_valid_trip AND payment_type_name = 'Credit card' THEN tip_amount END)` | USD | valid credit-card trips only | day,week,month | date,hour,borough,zone,fare_band | Commercial analytics lead | no |
| `tip_rate` | Tip rate (card) | `SUM(CASE WHEN is_valid_trip AND payment_type_name = 'Credit card' THEN tip_amount END) / NULLIF(SUM(CASE WHEN is_valid_trip AND payment_type_name = 'Credit card' THEN fare_amount END), 0)` | ratio | valid credit-card trips only | day,week,month | date,hour,borough,zone,fare_band | Commercial analytics lead | yes |
| `avg_distance` | Average distance | `AVG(CASE WHEN is_valid_trip THEN trip_distance_mi END)` | miles | valid trips only | day,week,month | date,hour,borough,zone,route,rate_code | Operations analytics lead | no |
| `avg_duration` | Average duration | `AVG(CASE WHEN is_valid_trip THEN duration_min END)` | minutes | valid trips only | day,week,month | date,hour,day_part,borough,zone,route | Operations analytics lead | no |
| `revenue_per_mile` | Revenue per mile | `SUM(CASE WHEN is_valid_trip AND trip_distance_mi > 0 THEN total_amount * sample_weight ELSE 0 END) / NULLIF(SUM(CASE WHEN is_valid_trip AND trip_distance_mi > 0 THEN trip_distance_mi * sample_weight ELSE 0 END), 0)` | USD per mile | valid trips with distance > 0 | day,week,month | date,hour,borough,zone,route,rate_code | Commercial analytics lead | no |
| `trips_per_active_hour` | Trips per active hour | `SUM(CASE WHEN is_valid_trip THEN sample_weight ELSE 0 END) / NULLIF(COUNT(DISTINCT CASE WHEN is_valid_trip THEN pickup_hour_ts END), 0)` | trips per hour | valid trips only | week,month | hour,day_type,borough,zone | Operations analytics lead | yes |
| `airport_trips` | Airport trips | `SUM(CASE WHEN is_valid_trip AND is_airport_trip THEN sample_weight ELSE 0 END)` | trips | valid trips only | day,week,month | date,hour,day_type,borough,zone | City strategy lead | no |
| `congestion_fee_revenue` | Congestion fee revenue | `SUM(CASE WHEN is_valid_trip THEN cbd_congestion_fee * sample_weight ELSE 0 END)` | USD | valid trips only; zero before Jan 2025 by design | day,week,month | date,hour,borough,zone | City strategy lead | no |
| `valid_trip_rate` | Valid-trip rate | `SUM(CASE WHEN is_valid_trip THEN sample_weight ELSE 0 END) / NULLIF(SUM(sample_weight), 0)` | ratio | ALL records (valid + invalid) | day,week,month | date,source_month,borough,vendor,payment_type | Data platform owner | no |
| `est_co2_kg` | Estimated CO2 (kg) | `SUM(CASE WHEN is_valid_trip THEN trip_distance_mi * sample_weight ELSE 0 END) * 0.40` | kg CO2 | valid trips only | week,month | borough,zone,route | City strategy lead | yes |

## Definitions in plain English

* **Trips** (`trips`): Count of completed, valid yellow-taxi trips, scaled to full volume by sample_weight.
* **Total revenue** (`total_revenue`): Sum of total_amount (fare + extras + MTA tax + tips + tolls + improvement surcharge + congestion surcharge + airport fee + CBD congestion fee). Cash tips are NOT captured.
* **Average fare** (`avg_fare`): Mean metered fare_amount per valid trip (excludes tips, tolls, taxes and surcharges).
* **Average tip (card)** (`avg_tip`): Mean tip_amount on credit-card trips. Cash tips are not recorded, so cash trips are excluded.
* **Tip rate (card)** (`tip_rate`): Card tips divided by card fares. Proxy for customer tipping behaviour; cash tips unobserved.
* **Average distance** (`avg_distance`): Mean taximeter trip_distance in miles.
* **Average duration** (`avg_duration`): Mean minutes from meter on to meter off.
* **Revenue per mile** (`revenue_per_mile`): Total revenue divided by total distance for valid trips with distance > 0.
* **Trips per active hour** (`trips_per_active_hour`): Valid trips divided by the number of distinct clock hours in which at least one valid trip started. Demand-intensity proxy, not driver utilisation.
* **Airport trips** (`airport_trips`): Valid trips that start or end at JFK, LaGuardia or Newark zones, or use the JFK/Newark rate code.
* **Congestion fee revenue** (`congestion_fee_revenue`): Sum of cbd_congestion_fee (MTA congestion relief zone toll, from 5 Jan 2025). Excludes the older NY State congestion_surcharge.
* **Valid-trip rate** (`valid_trip_rate`): Share of all loaded records that pass silver-layer quality rules. Data-quality KPI.
* **Estimated CO2 (kg)** (`est_co2_kg`): ESTIMATE ONLY: valid-trip miles x 0.40 kg CO2/mile (EPA average passenger vehicle). Ignores vehicle type, hybrids, deadhead miles and congestion.

## Key definitional choices

* **Total revenue includes** fare, extras, MTA tax, card tips, tolls, improvement surcharge, NY State congestion surcharge, airport fee and the CBD congestion fee (it is the TLC `total_amount`). Cash tips are not in the data.
* **Tip rate applies to credit-card trips only**, because cash tips are never recorded. Computed as card tips / card fares (not an average of per-trip rates, which small fares would distort).
* **Congestion fee revenue** is only the MTA CBD congestion relief zone toll (`cbd_congestion_fee`, from 5 Jan 2025). It is zero for earlier months by design, not missing.
* **Airport trips** start or end in JFK (132), LaGuardia (138) or Newark (1) zones, or use the JFK/Newark rate codes.
* **Valid-trip rate** is the only metric computed over all records, because it measures data quality.

## Cross-surface consistency (Q6.4)

| Surface | How it was queried | Trips, Mar 2025 | Total revenue, Mar 2025 | Avg fare, Mar 2025 |
|---|---|---|---|---|
| dbt | `select trips, total_revenue, avg_fare from analytics.monthly_kpis where pickup_month = '2025-03-01'` | 3,912,900 | $109,615,976.50 | $19.3128 |
| Superset | Chart "Consistency check: trips and revenue, Mar 2025" | 3,912,900 | $109,615,976.50 | $19.31 |
| AI assistant | "How many trips were there in March 2025?" / trips and revenue for March 2025 | 3,912,900 | $109,615,976.50 | n/a |

In the automated test environment all three returned identical values (2,005 trips, $58,463.52, $20.6289 on fixture data); `tests/test_e2e_smoke.py::test_trips_match_dbt_reference` asserts the assistant and dbt agree exactly.
