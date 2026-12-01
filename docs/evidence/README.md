# Evidence index

Screenshots taken on 30 Nov to 1 Dec 2026 on the Apple M4 iMac, real TLC data (10% sample).

| Question | File | Shows |
|---|---|---|
| Q12 | q12_services_healthy.png, q12_services_healthy_2.png | `docker compose ps`: all services up and healthy |
| Q2 | q2_ingest_six_months_drift.png | six months landed and loaded; SCHEMA DRIFT for cbd_congestion_fee in 2025-01 |
| Q2 | q2_safe_rerun_skipped_unchanged.png | re-run of 2025-01: landing and load skipped (same sha256) |
| Q2 | q2_failure_source_missing.png | 2030-01 request fails with HTTP 403 `source_missing` |
| Q2 | q2_ingestion_manifest.png | ops.ingestion_manifest: loaded, loaded_with_drift, skipped_unchanged, source_missing |
| Q4 | q4_dbt_build_pass_79.png, q4_dbt_build_log.png | dbt build on real data: PASS=79 (seeds, models, 56 tests) |
| Q5 | q5_run_success_graph.png, q5_run_success_graph_2.png | successful DAG run (Graph) |
| Q5 | q5_notify_pipeline_report_signals.png, q5_notify_log_full.png | pipeline report with the five operational signals |
| Q5 | q5_failure_run_graph_upstream_failed.png | failed run: check_source failed, downstream upstream_failed, nothing published |
| Q5 | q5_failure_log_http403_alert.png | failure log: HTTP 403, AirflowFailException, ALERT callback |
| Q5 | q5_runs_grid_success_failure_recovery.png | grid: success, re-run, two failures, recovery |
| Q5 | q5_load_bronze_durations_rerun.png, q5_recovery_run_load_bronze_success.png | recovery run load_bronze success |
| Q7 | q7_cross_filter_manhattan.png | Executive Pulse cross-filtered to Manhattan |
| Q7 | q7_drill_by_zone_manhattan.png, q7_drill_by_zone_tooltip.png | Drill by: Manhattan to pickup zone |
| Q7 | q7_drill_to_detail_trips.png | Drill to detail: trip-level rows (1.97M Manhattan rows) |
| Q13 | q13_d1_* ... q13_d6_* | the six dashboards (top and insight halves) |
| Q13 | q13_d2_demand_rhythm_top_fixed.png, q13_d6_city_airport_top_fixed.png | final versions: hour-of-day line charts that replaced two heatmaps which rendered empty (NaN) in Superset 4.1.1; the earlier q13_d2_*_top.png and q13_d6_*_top.png show the broken heatmaps |
| Q8 | q8_report_request_spec_preview.png | report request, data summary, preview tables, draft link |
| Q8 | q8_publish_blocked_no_confirm.png | publish blocked without confirmation |
| Q8 | q8_publish_confirm_ticked.png, q8_published_after_confirm.png | published only after explicit confirmation |
| Q9 | q9_answer_march_trips_provenance.png | answer with provenance, governed SQL, plan |
| Q9 / Q10 | q9_followup_only_manhattan_f4_claim.png | follow-up with active filter; shows failure F4 (unsupported comparison claim) |
| Q9 / Q10 | q9_guardrail_log_excerpt.jsonl | redacted `app/logs/assistant.jsonl` excerpt: one accepted plan + its parameterised SQL, one blocked prompt injection, one withheld narrative (F7) |
| Q10 | q10_f3_narrative_withheld_million.png | failure F3: correct narrative withheld by over-strict number check |
| Ops (optional) | ops_prometheus_targets_all_up.png | Prometheus targets all UP: cadvisor, 11 compose containers, postgres exporter |
| Ops (optional) | ops_grafana_platform_health.png | Grafana Platform health dashboard: Postgres up, CPU and memory per service, memory vs limits, connections |
| Q7 / Q11 | q11_rls_rule.png | Superset row-level security rule: Manhattan pickups only, pickup_borough = 'Manhattan' |
| Q7 / Q11 | q11_rls_manhattan_view.png | Logged in as manhattan_analyst (incognito): Geography dashboard shows Manhattan pickups only, borough filter has 1 option |
| Q13 D1 | q13_d1_quality_trend_borough_change_exclusions.png | Valid-trip rate by week, borough contribution to change (2025-02 vs 2025-03), before vs after quality exclusions, So what panel |
| Q13 D2 | q13_d2_three_month_baseline_falling_weeks.png | Monthly trips vs prior-three-month baseline; falling-demand weeks vs prior-four-week baseline |
| Q13 D3 | q13_d3_dropoff_growth_decline_routes_by_period.png | Fastest-growing and fastest-declining drop-off zones; top routes by service period |
| Q13 D3 | q13_d3_route_value_duration_distance_by_hour.png | High-revenue low-volume and high-volume low revenue-per-mile routes; duration and distance by hour for six busiest zones |
| Q13 D4 | q13_d4_tip_rate_hour_borough_short_long_payment.png | Tip rate by hour and by borough (card); short vs long trips by payment type; payment type volume, fare, distance, duration |
| Q13 D5 | q13_d5_valid_rate_borough_payment_month_quality_gate.png | Valid-trip rate by borough, payment type and month; month quality gate with pause decision |
| Q13 D6 | q13_d6_zone_growth_gap_action_plan.png | Zones where demand grew faster than revenue; evidence-backed action plan with follow-up analyses |
| Q8 | q8_ai_draft_in_superset.png | AI-created draft dashboard rendered inside Superset via the REST API: Draft status badge, AI-generated DRAFT label, governed metrics and source listed |
| Q4 | q4_dbt_lineage_bronze_to_metrics.png | dbt docs lineage (+fct_trip+): bronze.yellow_trips to stg, silver, fct_trip, analytics.trips, the analytics models, singular tests and governed metrics (generated 1 Dec, 23 models) |
| Q4 | q4_dbt_docs_fct_trip.png | dbt docs page for fct_trip: incremental, grain description, owner, columns and tests |
| Q4 | q4_dbt_test_pass_77.txt | Current dbt test run, 1 Dec 10:23: PASS=77 WARN=0 ERROR=0 (replaces the earlier PASS=79 build screenshot as current evidence) |
| Q9 / Q8 | q9_session_transcript.md, q9_session_transcript.json | Live 5-turn session plus reset, captured 1 Dec: answer with provenance, follow-up keeping context, wrong model narrative withheld (339,171 vs 3,391,710), injection blocked, invalid date rejected, unsupported refused with reason; full request/response JSON |
