# Requirements traceability (Q1 to Q13)

Each requirement is mapped to the file, table, chart or screenshot that evidences it, with an honest status. Every row was checked against the repository and the running stack on 1 Dec 2026, not written from memory.

**Status key:**
* **Done**: implemented and evidenced.
* **Partial**: implemented, but with a stated gap.
* **Limitation**: deliberately not done or not measurable, and disclosed in the README or docs.

**Scope note:** the assignment brief is not stored in the repository. Requirement wording comes from the Q-numbered sections of the docs (for example Q2.1, Q5.4, Q6.4 and Q7.3) and from the dashboard sub-question checklist. Screenshots are in `docs/evidence/`, indexed in `docs/evidence/README.md`.

**Verification run (1 Dec 2026, real data, 10% sample, Oct 2024 to Mar 2025):**
* `dbt build`: PASS=105, WARN=0, ERROR=0 (23 models, 5 seeds, 77 data tests).
* pytest: guardrails 28 passed, Airflow DAG 4 passed, end-to-end 3 passed.
* `infra/superset/audit_dashboards.py`: 61 charts on 6 dashboards, 0 failed (no errors, no empty results, no NULL series).
* Consistency check, March 2025: 3,912,900 trips and $109,615,976.50 in dbt `monthly_kpis`, the Superset consistency chart and the assistant.

## Q1. Proposal

| Requirement | Evidence | Status |
|---|---|---|
| Problem, users and the decisions they make | `docs/proposal.md` §1; README §1 | Done |
| Why a warehouse, governed metrics and BI come before AI | `docs/proposal.md` §2 | Done |
| Success measures / KPIs | `docs/proposal.md` §3; `docs/metric_catalogue.md` | Done |
| Risks and limits needing human review | `docs/proposal.md` §4; README §11 | Done |

## Q2. Source, ingestion and bronze layer

| Requirement | Evidence | Status |
|---|---|---|
| Q2.1 Source contract (columns, types, licence, publication lag) | `docs/source_contract.md` | Done |
| Six consecutive months, including a schema change | README §3 (Oct 2024 to Mar 2025, `cbd_congestion_fee` from Jan 2025); `q2_ingest_six_months_drift.png` | Done |
| Landing zone partitioned by year/month, with checksum | `airflow/dags/include/ingest.py` (`object_key`: `yellow/year=YYYY/month=MM/`, `sha256_file`, `is_parquet`) | Done |
| Ingestion manifest (every attempt recorded, plus a JSON copy) | `ops.ingestion_manifest`, `manifest_json_to_minio`; `q2_ingestion_manifest.png` | Done |
| Schema drift detection | `schema_hash` / `schema_version` in `ingest.py`; `docs/source_contract.md` "Schema drift detection" | Done |
| Q2.5 Idempotent re-run | `skipped_unchanged` on the same sha256; `q2_safe_rerun_skipped_unchanged.png` | Done |
| Q2.5 Missing source file | `source_missing` (HTTP 403); `q2_failure_source_missing.png` | Done |
| Bronze keeps source values recoverable, with lineage metadata | `docs/data_model.md` "Medallion layers"; bronze `_source_month`, batch, row number, `_ingested_at` | Done |
| Full-volume load | `DEMO_SAMPLE_FRACTION=0.1` (deterministic 10% sample, `sample_weight` scales volumes back up) | Limitation: sized for a 16 GB machine; disclosed in README §4 and §11 |

## Q3. Medallion data quality

| Requirement | Evidence | Status |
|---|---|---|
| Explicit typing and cleaning rules in silver | `dbt/models/silver/slv_trips.sql`; `money()` macro; `docs/data_quality.md` rules table (11 defects) | Done |
| Policy for bad records (retain and flag) | `docs/data_quality.md` "Policy"; `quality_status`, `primary_issue` | Done |
| Reconciliation: bronze to silver to gold, no rows lost | `analytics.reconciliation_bronze_silver`; test `assert_no_rows_lost_bronze_to_gold`; Dashboard 5 "Bronze to silver to gold reconciliation" | Done |
| Impact of exclusions on metrics | `analytics.exclusion_impact` (all records vs governed vs valid-only); Dashboard 1 "Before vs after quality exclusions". March 2025: 4,145,260 records, 3,912,900 governed trips, 3,035,630 valid-only | Done (added 1 Dec) |
| Exclusions by reason | `analytics.quality_summary`; Dashboard 5 "Excluded and flagged records by reason"; `docs/data_quality.md` | Done |

## Q4. Star schema, dbt models and tests

| Requirement | Evidence | Status |
|---|---|---|
| Star schema at a declared grain (one trip), seven dimensions | `dbt/models/gold/` (`fct_trip`, `dim_date`, `dim_time`, `dim_pickup_zone`, `dim_dropoff_zone`, `dim_payment_type`, `dim_rate_code`, `dim_vendor`); `docs/data_model.md` "Star schema" | Done |
| Incremental strategy and full-refresh rules | `fct_trip` incremental `delete+insert` by source month; `docs/data_model.md` "Incremental strategy and refreshes" | Done |
| dbt tests: keys, relationships, accepted values, business rules | `_gold.yml`, `_silver.yml`, `_analytics.yml`, `dbt/tests/` (77 tests); run log PASS=105 in `docs/evaluation.md` | Done |
| Reusable macros | `money`, `surrogate_key`, `safe_divide`, `generate_schema_name`, `governed_metric`, test `expression_is_true` (`dbt/macros/`) | Done |
| Data dictionary | `docs/data_model.md` "Data dictionary: analytics.trips" | Done |
| Evidence screenshot | `q4_dbt_build_pass_79.png`, `q4_dbt_build_log.png` | Partial: the screenshots show the earlier PASS=79 run; the current PASS=105 run is recorded in `docs/evaluation.md` (new screenshot listed below) |

## Q5. Orchestration and operational signals

| Requirement | Evidence | Status |
|---|---|---|
| Monthly DAG with ordered tasks | `airflow/dags/nyc_taxi_pipeline.py` (`schedule="0 6 15 * *"`); test `test_order`; `q5_run_success_graph.png` | Done |
| No overlapping runs, no surprise backfill | `max_active_runs=1`, `catchup=False`; test `test_no_overlapping_runs` | Done |
| Retries, failure alerting, SLA | `retries: 2`, `retry_delay` 2 min, `on_failure_callback`, `sla_miss_callback`, `sla=2h` on publish; `q5_failure_log_http403_alert.png` | Done |
| Publish gated on tests | `publish_analytics` downstream of `dbt_test_core`, `trigger_rule="none_failed"`; test `test_publish_gated_on_tests` | Done |
| Failure and recovery demonstrated | `q5_failure_run_graph_upstream_failed.png`, `q5_runs_grid_success_failure_recovery.png`, `q5_recovery_run_load_bronze_success.png` | Done |
| Q5.4 Operational signals (freshness, source lag, volume vs prior, rejected rate, dbt pass rate) | `airflow/dags/include/signals.py`; `ops.pipeline_run_signals` to `analytics.pipeline_health`; Dashboard 5 "Pipeline health signals"; `q5_notify_pipeline_report_signals.png` | Done |
| Alerting to people (Slack or email) | Alerts are written to `ops.pipeline_run_signals` and the task log | Limitation: no external notification channel (README §12) |

## Q6. Metric layer

| Requirement | Evidence | Status |
|---|---|---|
| Governed metric catalogue (formula, filters, grains, dimensions, owner, proxy flag) | `dbt/seeds/metric_catalogue.csv` (13 metrics) as `analytics.metric_catalogue`; `docs/metric_catalogue.md` | Done |
| One definition used by every surface | Superset loads formulas from the catalogue (`setup_superset.py` `catalogue_metrics`); the assistant validates against it; derived dbt models use `governed_metric()` | Done |
| Q6.3 Semantic layer (MetricFlow) | `dbt/models/semantic/_semantic.yml` (1 semantic model, 18 metrics parsed by dbt) | Partial: declared and validated by dbt, not queried at run time; the catalogue plus the certified dataset is the working semantic layer (README §11) |
| Q6.4 Cross-surface consistency | `docs/metric_catalogue.md` table; Superset chart "Consistency check: trips and revenue, Mar 2025"; `tests/test_e2e_smoke.py::test_trips_match_dbt_reference`; test `assert_derived_models_match_governed_kpis`. Re-run 1 Dec: 3,912,900 trips, $109,615,976.50 on all surfaces | Done |

## Q7. Dashboards (design and interaction)

| Requirement | Evidence | Status |
|---|---|---|
| Six dashboards, each for one strategic question | `infra/superset/setup_superset.py`; `docs/dashboards.md` | Done |
| Certified dataset, governed metrics with tooltips | `ensure_dataset` certification; metric descriptions from the catalogue | Done |
| Native filters (date, borough, day type, payment type) and cross-filtering | `native_filters`, `cross_filters_enabled`; `q7_cross_filter_manhattan.png` | Done |
| Q7.3 Drill-down path | `superset_config.py` feature flags; `q7_drill_by_zone_manhattan.png`, `q7_drill_to_detail_trips.png` | Done |
| Last-refreshed and completeness on every dashboard | `analytics.data_freshness` table chart on all six | Done |
| Every chart returns data | `infra/superset/audit_dashboards.py`: 61/61 OK | Done |

## Q8. AI report and dashboard builder

| Requirement | Evidence | Status |
|---|---|---|
| Q8.1 Structured report request, validated against the catalogue | `app/schemas.py` `ReportRequest`; `docs/ai_assistant.md` "Q8"; `q8_report_request_spec_preview.png` | Done |
| Preview, data summary and narrative from aggregates only | `/api/report/plan` in `app/main.py`; `docs/ai_assistant.md` steps 3 and 4 | Done |
| Draft dashboard through the Superset API | `app/superset_api.py`; `[DRAFT]` dashboards with slug `ai-draft-<id>` | Done |
| Publishing only after explicit confirmation | `/api/report/publish` blocks unless `confirm=true`; `q8_publish_blocked_no_confirm.png`, `q8_published_after_confirm.png` | Done |
| Least-privilege account for draft creation | Drafts are created with the Superset admin account | Limitation: disclosed in README §11 |

## Q9. Conversational analytics

| Requirement | Evidence | Status |
|---|---|---|
| The LLM plans; the database calculates; no free SQL from the model | `app/llm.py`, `app/query.py` (parameterised templates, SQLGlot policy); `docs/ai_assistant.md` | Done |
| Session-aware follow-ups and visible active filters | `SESSIONS` context in `app/main.py`; `q9_followup_only_manhattan_f4_claim.png` | Done |
| Read-only credentials, timeouts, row caps | `ai_reader` role (read-only, 10 s, `search_path=analytics`); `AI_MAX_ROWS=500` | Done |
| Citations and provenance on every answer | `provenance` in the response; `q9_answer_march_trips_provenance.png` | Done |
| Graceful handling (vague, empty, unanswerable, model down) | `docs/ai_assistant.md` "Graceful handling" table | Done |

## Q10. Evaluation, safety and testing

| Requirement | Evidence | Status |
|---|---|---|
| Evaluation pack | `tests/eval/cases.json` (18 cases), `tests/eval/run_eval.py`, results for three prompt variants (`results_v1_minimal.*`, `results_v2_catalogue.*`, `results_v3_guarded.*`) | Done |
| Prompt-variant comparison | `docs/ai_assistant.md` "Prompt variants"; `docs/evaluation.md` | Done |
| Automated tests | 28 guardrail, 4 DAG, 3 end-to-end, 77 dbt tests: all pass (run above) | Done |
| Observed failures and specific fixes | `docs/evaluation.md` "Observed failure and specific improvement" (F1 onwards); `q10_f3_narrative_withheld_million.png`, `q9_followup_only_manhattan_f4_claim.png` | Done |
| Narrative number check (unsupported claims withheld) | `unsupported_numbers` in `app/llm.py`; seen live on 1 Dec ("Model narrative withheld: it claimed a change over time...") | Done |

## Q11. Security, governance and ethics

| Requirement | Evidence | Status |
|---|---|---|
| Least-privilege database roles | `infra/postgres/init/01_roles_and_schemas.sh` (`loader`, `transformer`, `superset_reader`, `ai_reader`); `docs/governance.md` | Done |
| BI and AI see only the published analytics schema | grants in the init script and `dbt_project.yml` (`+grants` on analytics) | Done |
| Row-level security in Superset | `infra/superset/setup_rls.py` (Manhattan Analyst role, re-applied 1 Dec to all 11 analytics datasets); `docs/governance.md`; evidence `q11_rls_rule.png`, `q11_rls_manhattan_view.png` | Done (demo role; no SSO) |
| Secrets kept out of the repo | `.env` gitignored, `.env.example` placeholders; `docs/governance.md` "Secrets and configuration" | Done |
| Lineage visible to end users | Provenance in AI answers; certified datasets; `docs/governance.md` "Lineage"; dbt docs task | Done |
| Responsible interpretation (proxies, estimates, outer-borough caveat) | `is_proxy` flags; CO2 labelled ESTIMATE; `docs/governance.md` "Responsible interpretation"; dashboard caveats | Done |

## Q12. Delivery and reproducibility

| Requirement | Evidence | Status |
|---|---|---|
| One-command start | `docker-compose.yml`, `docker compose up -d`; README §4 | Done |
| Health checks and volumes | Health checks on Postgres, Airflow, Superset and the app; named volumes | Done (MinIO image has no shell, so readiness is checked in code; disclosed) |
| Configuration through `.env.example` | `.env.example` | Done |
| Services healthy | `q12_services_healthy.png`, `q12_services_healthy_2.png` | Done |
| Optional observability and backup | `docs/observability.md` (`ops` profile); `ops_*.png` | Done (optional) |

## Q13. Dashboard insights (sub-questions)

The full sub-question-to-chart map is in `docs/dashboards.md` "Sub-question coverage". Charts added on 1 Dec are marked *(new)*.

| Dashboard | Sub-question | Evidence (chart) | Status |
|---|---|---|---|
| 1 Executive Pulse | Weekly and monthly trends for trips and revenue | Weekly trips; Weekly revenue; monthly components table | Done |
| 1 | Valid-trip rate trend | Valid-trip rate by week *(new)* | Done |
| 1 | Borough contribution to change | Borough contribution to change: 2025-02 vs 2025-03 *(new)*; "So what?" text: Manhattan +392,370 (75% of the +526,290 change) | Done |
| 1 | Before vs after excluding invalid / suspicious records | Before vs after quality exclusions *(new)*, from `analytics.exclusion_impact` | Done |
| 1 | Latest-month completeness | Last refreshed table (`latest_month_completeness`) | Done |
| 2 Demand Rhythm | Unusual seasonality vs prior-three-month baseline | Monthly trips vs prior-three-month baseline *(new)*: Mar 2025 +14.0% (above baseline) | Done (baseline exists only for Jan to Mar 2025 in a six-month window) |
| 2 | Morning, evening and late-night peaks | Trips by hour per weekday; Trips by service period and day type | Done |
| 2 | Falling-demand periods | Falling-demand weeks vs prior-four-week baseline *(new)*: 3 weeks below -10%, deepest the week of 23 Dec 2024 (-37.3%) | Done |
| 3 Geography and Routes | Fastest-growing and declining drop-off zones | Fastest-growing / Fastest-declining drop-off zones *(new)*, from `analytics.zone_growth` | Done (Jan to Mar vs Oct to Dec; seasonality caveat shown) |
| 3 | Routes by time period | Top routes by service period *(new)* | Done |
| 3 | High-revenue low-volume / high-volume low-revenue-per-mile routes | Two route tables *(new)* | Done |
| 3 | Duration and distance by zone, controlling for hour | Average duration / Average distance by hour, six busiest pickup zones *(new)* | Done |
| 4 Fare and Payment | Tip rate by fare band, hour, borough | Tip rate by fare band; by hour *(new)*; by pickup borough *(new)* | Done |
| 4 | Tip rate by payment type | Payment type table *(new)* | Limitation: tips are recorded only for card payments, so tip rate by payment type exists for card only (governed definition of `tip_rate`) |
| 4 | Short vs long trips by payment and tipping | Short vs long trips by payment type *(new)*; Tip rate by trip length | Done |
| 4 | Rate codes by fare, distance, duration | Rate codes table | Done |
| 5 Efficiency and Anomalies | Rejected rate by vendor, borough, payment type, month | Valid-trip rate by vendor and month; by pickup borough *(new)*; by payment type *(new)*; by month *(new)* | Done |
| 5 | Unexpected batch row-count changes | Month quality gate *(new)*, from `analytics.month_quality_gate` (rows per day vs prior month, alert above 25%); pipeline signal `volume_vs_prior_pct` | Done (no month triggered an alert; largest +14.0% in Feb 2025) |
| 5 | Decisions to pause | Month quality gate `decision` column *(new)* + rule in "So what?" | Done (all 6 months OK; Mar 2025 valid rate 94.4% against the 90% threshold) |
| 6 City and Airport | Zones with demand growth but weak revenue growth | Zones where demand grew faster than revenue *(new)* | Done |
| 6 | Three evidence-backed actions, each with a follow-up analysis | Action plan panel *(new)*; numbers computed from governed metrics at build time | Done |
| All | Screenshots of the final dashboards | `q13_d1_*` to `q13_d6_*` (original rows) plus `q13_d1_quality_trend_borough_change_exclusions.png`, `q13_d2_three_month_baseline_falling_weeks.png`, `q13_d3_dropoff_growth_decline_routes_by_period.png`, `q13_d3_route_value_duration_distance_by_hour.png`, `q13_d4_tip_rate_hour_borough_short_long_payment.png`, `q13_d5_valid_rate_borough_payment_month_quality_gate.png`, `q13_d6_zone_growth_gap_action_plan.png` (charts added 1 Dec) | Done |

## Disclosed limitations (summary)

All of these are stated in README §11 or the docs named above:
* 10% sample.
* Fixed historical window.
* Yellow taxis only (outer-borough demand under-represented).
* Card-only tips.
* CO2 is an estimate.
* MetricFlow is not queried.
* 3B local model.
* Assistant drafts use the admin account.
* No RLS beyond the demo role.
* MinIO has no in-container health check.
* No external alert channel.
