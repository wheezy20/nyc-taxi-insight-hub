# NYC Taxi Insight Hub

DS6102 Data Warehousing and Information Retrieval, end-of-semester project. Eyram Wilson, Academic City University College, 2026/2027.

An end-to-end data warehouse, BI and AI analytics platform for MetroMove Analytics. It turns NYC TLC Yellow Taxi trip files into governed metrics, six strategic dashboards and a safe natural-language assistant. Any number can be traced from the raw Parquet file through bronze, silver and gold, into a governed metric, and on to a chart or an AI answer.

## 1. Problem

Operations, city-planning and commercial teams receive monthly trip files but cannot easily tell whether demand is changing, which zones need attention, what drives revenue, or whether an unusual fare is a data problem. Full proposal with users, decisions, KPIs and risks: [docs/proposal.md](docs/proposal.md).

## 2. Architecture

```mermaid
flowchart LR
  TLC[TLC Parquet + zones] --> MINIO[MinIO landing] --> BRONZE[(bronze)] --> SILVER[(silver)] --> GOLD[(gold star schema)] --> ANALYTICS[(analytics: certified + metrics)]
  ANALYTICS --> SUPERSET[Superset: 6 dashboards]
  ANALYTICS --> APP[FastAPI assistant] <--> OLLAMA[Ollama qwen2.5:3b]
  APP --> SUPERSET
  AIRFLOW[Airflow monthly DAG] -.-> MINIO & BRONZE & SILVER & GOLD & ANALYTICS
```

| Component | Tool | Where |
|---|---|---|
| Landing zone | MinIO (S3-compatible), partitioned `yellow/year=YYYY/month=MM/`, sha256 + JSON manifests | `airflow/dags/include/ingest.py` |
| Warehouse | PostgreSQL 16, schemas `bronze`, `silver`, `gold`, `analytics`, `ops` | `infra/postgres/init/` |
| Transformation and tests | dbt Core 1.8 + dbt-postgres; 22 models (+ MetricFlow time spine), 5 seeds, 77 tests, MetricFlow YAML | `dbt/` |
| Orchestration | Apache Airflow 2.10, monthly, publish gate, signals | `airflow/dags/nyc_taxi_pipeline.py` |
| BI | Apache Superset 4.1, dashboards as code via REST API | `infra/superset/` |
| AI assistant | FastAPI + Ollama + Pydantic + SQLGlot + Superset REST API | `app/` |
| Delivery | Docker Compose, health checks, volumes, `.env.example` | `docker-compose.yml` |

Detailed diagrams, star schema and data dictionary: [docs/data_model.md](docs/data_model.md).

**Justified deviations from the baseline stack:** MinIO runs the Chainguard build (`cgr.dev/chainguard/minio`) because MinIO removed `minio/minio` and `minio/mc` from Docker Hub in September 2026. Same server, maintained image; bucket creation moved into the ingestion code. Ollama runs on the host by default so it can use the Apple GPU; a containerised Ollama is available with `--profile ollama`.

## 3. Source contract

NYC TLC Yellow Taxi monthly Parquet (`https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_YYYY-MM.parquet`) and the taxi zone lookup CSV. Six consecutive months, **October 2024 to March 2025**, chosen so the window includes the January 2025 congestion-pricing schema change (`cbd_congestion_fee`). Columns, drift detection, licence and operational behaviour (missing file, re-run, new column): [docs/source_contract.md](docs/source_contract.md).

## 4. Setup

**Requirements:** Docker Desktop with about 10 GB memory allocated, 15 GB free disk, Ollama on the host (`brew install ollama`, `ollama pull qwen2.5:3b`). Tested on an Apple M4 iMac with 16 GB RAM. Peak usage is roughly Postgres 1 to 2 GB, Airflow 2.5 GB, Superset 1.5 GB, app 0.2 GB, Ollama about 2.5 GB.

```bash
cp .env.example .env            # change every password
docker compose up -d --build    # one command: Postgres, MinIO, Airflow, Superset, assistant
docker compose ps               # all services healthy (MinIO has no shell for a health check; readiness is checked by ingest.py)
```

| Service | URL | Login |
|---|---|---|
| Airflow | http://localhost:8080 | `AIRFLOW_ADMIN_USER` / `AIRFLOW_ADMIN_PASSWORD` |
| Superset | http://localhost:8088 | `SUPERSET_ADMIN_USER` / `SUPERSET_ADMIN_PASSWORD` |
| Assistant | http://localhost:8000 | none (local demo) |
| MinIO console | http://localhost:9001 | `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` |
| Grafana (optional `ops` profile, section 13) | http://localhost:3000 | `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` |
| Prometheus (optional `ops` profile) | http://localhost:9090 | none (local only) |

**Smaller demonstration dataset:** `DEMO_SAMPLE_FRACTION` in `.env` (default `0.1`) loads a deterministic every-k-th-row sample of each month; `sample_weight` scales volumes back to full-population estimates. Set `1.0` for full data on a larger machine. For offline development, `tests/fixtures/make_bronze_fixture.py` builds a synthetic six-month bronze layer with planted defects.

## 5. Load a demonstration month and run the pipeline

**Airflow (recommended):** open the `nyc_taxi_monthly_pipeline` DAG, unpause it, click ▶, enter `2025-03` in **months** and trigger. Tasks: check_source, refresh_zone_lookup, land_to_minio, load_bronze, dbt_source_freshness, dbt_run_core, dbt_test_core, record_signals, publish_analytics, dbt_docs_generate, notify. Tick **force_reload** to replace a month.

**Command line equivalents:**
```bash
docker compose exec airflow-scheduler python /opt/airflow/dags/include/ingest.py --zones
docker compose exec airflow-scheduler python /opt/airflow/dags/include/ingest.py --month 2025-03
docker compose exec airflow-scheduler bash -c "cd /opt/dbt && dbt build --profiles-dir ."
docker compose exec superset python /app/setup_superset.py      # build the six dashboards
```

**Reliability:** `max_active_runs=1` prevents overlapping runs; `catchup=False`; every task is idempotent (checksum skip, atomic month replace, incremental dbt); 2 retries with backoff; failure callback writes alerts to `ops.pipeline_run_signals`; SLA on publish; analytics is rebuilt only if core tests pass. Signals: data freshness, source lag, volume vs prior month, rejected-row rate, dbt test pass rate (`analytics.pipeline_health`).

## 6. Medallion and star-schema choices

* **Bronze** keeps source values recoverable and adds batch, file, month, row-number and ingestion-time metadata.
* **Silver** types everything and flags 11 defects; nothing is deleted (retain-and-flag policy, reconciliation proves no rows are lost): [docs/data_quality.md](docs/data_quality.md).
* **Gold** is a star at the grain of one trip record: `fct_trip` with seven dimensions (date with holidays, time with service periods, role-playing pickup and drop-off zones, payment type, rate code, vendor). Incremental `delete+insert` by source month.
* **Analytics** is the only schema BI and AI can read.

## 7. Metric definitions

13 governed metrics (Trips, Total revenue, Average fare, Average tip, Tip rate, Average distance, Average duration, Revenue per mile, Trips per active hour, Airport trips, Congestion fee revenue, Valid-trip rate, Estimated CO2) with formula, filters, grains, dimensions, owner and proxy flag: [docs/metric_catalogue.md](docs/metric_catalogue.md). One formula drives dbt, Superset and the assistant, and the three agree exactly (consistency table in the same document).

## 8. Dashboard guide

Six dashboards with filters, cross-filtering, drill-down, last-refreshed tables and "so what?" insights: [docs/dashboards.md](docs/dashboards.md). Screenshots in `docs/evidence/`.

## 9. AI safety design

The model plans and explains; the database calculates. Guard, structured output, catalogue validation, parameterised governed templates, SQLGlot policy, read-only role with timeouts, narrative number check, provenance on every answer, and explicit confirmation before publishing a dashboard: [docs/ai_assistant.md](docs/ai_assistant.md). Security, lineage and responsible-use note: [docs/governance.md](docs/governance.md).

## 10. Evaluation results

18-case evaluation pack, prompt-variant comparison, automated tests and observed failures with fixes: [docs/evaluation.md](docs/evaluation.md).

```bash
pytest tests/unit/test_assistant_guardrails.py                 # 34 guardrail tests
APP_URL=http://localhost:8000 PGHOST=localhost AI_READER_PASSWORD=... pytest tests/test_e2e_smoke.py
docker compose cp tests/eval app:/tmp/eval && docker compose exec app python /tmp/eval/run_eval.py --url http://localhost:8000
```

## 11. Known limitations

* **10% sample** per month to fit a 16 GB machine; volumes are estimates (stated wherever shown).
* **Fixed historical window** (Oct 2024 to Mar 2025). The `source_lag_months` signal correctly alerts that the data is far behind today. When the DAG was first unpaused, its scheduled interval loaded August 2026 (the newest published month), which shows scheduling works; that month was removed from bronze and marked `removed_out_of_scope` in the manifest so the analysis window stays six consecutive months, followed by a dbt full refresh.
* **Yellow taxis only.** Outer-borough demand is under-represented; volume is a demand proxy, never evidence of under-service.
* **Tips are card only**; CO2 is a distance-based estimate; driver earnings, wait times, cancellations and profitability cannot be measured and are refused.
* **MetricFlow is declared and validated but not queried**; the catalogue table plus certified Superset dataset is the fallback semantic layer.
* **Small local LLM (3B):** planning quality depends on the prompt variant. Validation means bad plans are rejected, not executed, but some valid questions may need rephrasing.
* The assistant creates Superset drafts with the admin account; production should use a dedicated limited user. Row-level security is demonstrated with one Superset role (`Manhattan Analyst`, filter `pickup_borough = 'Manhattan'` on `analytics.trips`, created by `infra/superset/setup_rls.py`); production would add one role per borough and SSO group mapping. Summary datasets without a borough column (for example `monthly_kpis`) are not borough-filtered.
* MinIO uses a third-party maintained image without an in-container health check.
* **No prior-year baseline.** Six months (Oct 2024 to Mar 2025) cannot support year-over-year seasonality; Demand Rhythm uses weekly and month-over-month trends and the prior-three-month baseline instead. Loading Oct 2023 to Mar 2024 would enable it.
* **Model layering.** The brief's staging, intermediate and mart layers map to `staging` (stg_*), `silver` (intermediate: typing, flags, dedup) and `gold` plus `analytics` (marts). There is no separate folder named `intermediate`.

## 12. Future improvements

* Run MetricFlow (`dbt-metricflow`) and point Superset and the assistant at a semantic API.
* Full-volume loads on larger hardware; partition `fct_trip` by month.
* Great Expectations or Soda for distribution checks (e.g. fare per mile drift); OpenMetadata for column-level lineage.
* Slack or email alerting from the failure callback; Prometheus and Grafana for service metrics.
* Superset row-level security (e.g. borough managers see their borough), a dedicated assistant service account, and SSO.
* Join green taxi and FHV data plus the zone shapefile for maps and a fairer view of outer-borough demand.

## 13. Optional observability and backup (`ops` profile)

An opt-in layer that the default `docker compose up -d` never starts: Prometheus, postgres-exporter (read-only `pg_monitor` role), cAdvisor, Grafana with a provisioned **Platform health** dashboard (container CPU and memory per service, Postgres connections, database size, transaction rate), and a daily `pg_dump` of `warehouse` that keeps the last 7 dumps. It watches the platform, while `analytics.pipeline_health` keeps watching the data. Setup, the one-off monitoring-role script, backup and restore commands, and the reasons it sits behind a profile: [docs/observability.md](docs/observability.md).

```bash
docker compose --profile ops up -d     # Prometheus http://localhost:9090, Grafana http://localhost:3000
```

## Repository layout

```
airflow/   DAG and ingestion/signals code      dbt/      models, seeds, macros, tests, semantic YAML
app/       FastAPI assistant + UI              infra/    Postgres roles, Superset config and dashboards-as-code
docs/      proposal, contract, data model, quality, metrics, dashboards, AI design, governance, evaluation, evidence/
tests/     unit, e2e smoke, eval pack, fixtures, mock model    data/sample/  (small samples only; raw data is not committed)
```
