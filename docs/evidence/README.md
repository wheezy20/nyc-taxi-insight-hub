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
| Q10 | q10_f3_narrative_withheld_million.png | failure F3: correct narrative withheld by over-strict number check |
| Ops (optional) | ops_prometheus_targets_all_up.png | Prometheus targets all UP: cadvisor, 11 compose containers, postgres exporter |
| Ops (optional) | ops_grafana_platform_health.png | Grafana Platform health dashboard: Postgres up, CPU and memory per service, memory vs limits, connections |
| Q7 / Q11 | q11_rls_rule.png | Superset row-level security rule: Manhattan pickups only, pickup_borough = 'Manhattan' |
| Q7 / Q11 | q11_rls_manhattan_view.png | Logged in as manhattan_analyst (incognito): Geography dashboard shows Manhattan pickups only, borough filter has 1 option |
