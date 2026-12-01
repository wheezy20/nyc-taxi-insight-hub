# NYC Taxi Insight Hub: proposal

**Client:** MetroMove Analytics (operations, city planning and commercial teams)
**Author:** Eyram Wilson, DS6102 Data Warehousing and Information Retrieval
**Scope of this release:** NYC TLC Yellow Taxi trips, October 2024 to March 2025 (six consecutive months)

## 1. Problem and decisions

MetroMove receives monthly TLC trip files but cannot quickly tell whether demand is changing, which zones need attention, what drives revenue, or whether an unusual fare is a data error or a real event. Each team works from its own extracts, so the same question gets different answers.

| User | Decision the platform should improve |
|---|---|
| Operations lead | **Capacity planning:** which hours, days and boroughs need more or fewer vehicles next month |
| City strategy lead | **Zone monitoring:** which zones and routes are growing, declining or showing disruption; airport demand |
| Commercial analyst | **Fare-policy review:** what drives revenue (volume, distance, fares, tolls, congestion fee) and how tipping and payment mix change |
| Data platform owner | **Data trust:** whether a month is complete and clean enough to support any of the decisions above |

## 2. Why a warehouse, governed metrics and BI come before an AI assistant

An AI assistant is only as trustworthy as the numbers it can reach. If it reads raw files, it inherits every duplicate, negative fare and impossible trip, and different questions quietly use different definitions of "revenue". So we build in this order:

1. **Warehouse with layers:** raw files are kept unchanged (bronze), cleaned and flagged (silver), then organised for decisions (gold). Any number can be traced back to the file it came from.
2. **Governed metrics:** "Trips", "Total revenue", "Tip rate" and the rest are defined once, with an owner and explicit filters, in a single catalogue.
3. **BI dashboards** use only those definitions, so a manager sees the same figure everywhere.
4. **The AI assistant comes last.** It may only pick from the approved metrics and filters; the database calculates the answer and the model explains it. It cannot invent a metric, write SQL or see raw data.

## 3. Success measures

| # | Area | KPI | Target | How it is measured |
|---|---|---|---|---|
| 1 | Data freshness | A newly published TLC month is loaded and published within 24 hours of the scheduled run | 100% of months | `ops.pipeline_run_signals` (data_freshness_days, source_lag_months) |
| 2 | Data quality | Valid-trip rate per month (records passing all silver rules) | at least 90%; below 90% pauses decisions for that month | `analytics.reconciliation_bronze_silver.invalid_pct` |
| 3 | Data quality | Bronze, silver and gold row counts reconcile for every month | 100% | dbt test `assert_no_rows_lost_bronze_to_gold` |
| 4 | Dashboard usefulness | Each of the six dashboards answers its strategic question and ends with an insight and a next question; tracked by monthly user sign-off | 6 of 6 signed off; at least 3 decisions per quarter cite a dashboard | review log |
| 5 | AI trustworthiness | Evaluation pack pass rate, with zero answers containing numbers that are not in the query result | at least 85% pass; 0 invented figures | `tests/eval/run_eval.py`, narrative number check log |
| 6 | AI trustworthiness | Same metric agrees across dbt, Superset and the assistant | exact match | consistency check (docs/metric_catalogue.md) |
| 7 | Delivery reliability | Airflow monthly run success rate without manual intervention; dbt test pass rate | at least 95% runs; 100% tests | Airflow run history, dbt_test_pass_rate_pct signal |

## 4. Risks and limits that need human review

1. **Source data quality.** Records are vendor supplied and TLC does not guarantee accuracy. Negative fares, impossible speeds and out-of-period timestamps occur. Mitigation: silver flags every record, invalid records are excluded from approved metrics but kept and counted, and a month below 90% valid needs analyst sign-off.
2. **LLM-generated insight.** A small local model can misread a question or describe numbers wrongly. Mitigation: structured plans validated against the catalogue, parameterised queries only, a check that rejects any narrative containing figures not present in the result, and an explicit confirmation before anything is published. AI output is a draft for a human, never a final report.
3. **Observational data, not causation.** Trip records show what happened, not why. A fall in trips after the congestion fee does not prove the fee caused it. Dashboards say "associated with", not "caused by".
4. **Coverage and proxies.** Yellow taxis serve mainly Manhattan and the airports; outer-borough demand is largely served by green taxis and app-based services that are not loaded. Low yellow-taxi volume is therefore not evidence that a zone is underserved. Tip metrics cover card payments only. CO2 is a distance-based estimate. Driver earnings, wait times, cancellations and profitability cannot be measured and the assistant refuses those questions.
5. **Sampling.** This release loads a 10% systematic sample of each month to fit a 16 GB machine; volumes are scaled by `sample_weight`. Averages and rates are unaffected, but small zones and rare events carry more sampling noise.
6. **Data lag.** TLC publishes about two months after month end, and this release covers a fixed historical window. The source_lag_months signal makes that visible rather than hiding it.
