# Security, governance and ethical use (Q11)

## Least-privilege roles

Defined in `infra/postgres/init/01_roles_and_schemas.sh`, applied when Postgres first starts.

| Role | Used by | Can | Cannot |
|---|---|---|---|
| `loader` | Airflow ingestion (`ingest.py`) | create and write `bronze`, `ops` | read or write silver, gold, analytics |
| `transformer` | dbt | read `bronze` and `ops`; own and build `silver`, `gold`, `analytics`; create temp tables (incremental models) | write bronze or ops |
| `superset_reader` | Superset database connection | `SELECT` on `analytics` only; read-only transactions; 60 s timeout | see bronze/silver/gold, write anything |
| `ai_reader` | AI assistant | `SELECT` on `analytics` only; read-only transactions; 10 s statement timeout; search_path pinned to analytics | see any other schema, write, run long queries |

Key statements:

```sql
REVOKE ALL ON DATABASE warehouse FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA analytics TO superset_reader, ai_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE transformer IN SCHEMA analytics GRANT SELECT ON TABLES TO superset_reader, ai_reader;
ALTER ROLE ai_reader SET default_transaction_read_only = on;
ALTER ROLE ai_reader SET statement_timeout = '10s';
GRANT TEMPORARY ON DATABASE warehouse TO transformer;   -- added after testing, see below
```

**Verified behaviour** (test run):
```
ai_reader> select count(*) from bronze.yellow_trips;   ERROR: permission denied for schema bronze
ai_reader> create table analytics.x(a int);            ERROR: cannot execute CREATE TABLE in a read-only transaction
```

**Lesson recorded:** the first version also revoked `TEMPORARY`, which broke dbt incremental models (`permission denied to create temporary tables`). The fix granted only `TEMPORARY`, and only to `transformer`.

The assistant has two more layers on top of the database role: a SQLGlot check that only allows one `SELECT` against `analytics.trips`, and the fact that the model never writes SQL at all (see `app/query.py`).

## Row-level security in Superset

Database roles isolate schemas (Superset and the assistant can only read `analytics`). On top of that, Superset applies row-level security by role: `infra/superset/setup_rls.py` creates a `Manhattan Analyst` role with read access to the certified analytics datasets and an RLS filter `pickup_borough = 'Manhattan'` on `analytics.trips`, plus a view-only demo user `manhattan_analyst`. Logged in as that user, every chart built on `trips` shows Manhattan pickups only; an admin sees all boroughs. Production would add one role per borough and map them to SSO groups. Limitation: summary datasets without a borough column (such as `monthly_kpis`) are not borough-filtered.

## Secrets and configuration

* All passwords, tokens and model settings live in `.env`, which is git-ignored. `.env.example` is the committed template with placeholder values only.
* No credentials are hard-coded. Code reads `os.environ` (Python) or `env_var()` (dbt `profiles.yml`).
* The assistant's guard refuses requests for passwords or connection strings, and the model is never given credentials.

Redacted configuration example (the shape of a real `.env`):
```
POSTGRES_SUPERUSER_PASSWORD=************
LOADER_PASSWORD=************
TRANSFORMER_PASSWORD=************
SUPERSET_READER_PASSWORD=************
AI_READER_PASSWORD=************
SUPERSET_SECRET_KEY=<openssl rand -base64 42>
OLLAMA_MODEL=qwen2.5:3b
AI_QUERY_TIMEOUT_MS=10000
AI_MAX_ROWS=500
```

**Known limitation:** the assistant uses the Superset admin account to create draft dashboards. In production it should have its own Superset user with Alpha permissions on the certified datasets only.

## Lineage and visibility to end users

* **File to row:** every bronze row carries `_batch_id`, `_source_file`, `_source_month`, `_ingested_at` and `_row_id`. `ops.ingestion_manifest` records the checksum, schema hash, row counts and status of every attempt.
* **Row to model:** `fct_trip` and `analytics.trips` keep `source_row_id` and `source_batch_id`, so any trip on a dashboard can be traced to its raw record. dbt docs show model-level lineage from `source.bronze.yellow_trips` to `analytics.trips`.
* **Model to dashboard and answer:** Superset datasets are certified, and each metric's description shows its formula, filters and owner from `analytics.metric_catalogue`. Every AI answer returns provenance: metric definitions, source table, source period, last refresh time, filters and the exact SQL with parameters.
* **Quality status is visible:** Dashboard 5 shows reconciliation and rejected-record reasons, every dashboard shows a last-refreshed table, and AI answers list their limitations.

## Responsible interpretation

| Risk | How the platform handles it |
|---|---|
| **Misleading conclusions from observational data** | Insights say "associated with", never "caused by". The congestion-fee dashboard is explicitly framed as a question to investigate, not proof of effect. |
| **Under-coverage and data error** | Yellow taxis are a subset of NYC mobility. The 10% sample, invalid-record exclusions and source lag are stated on dashboards and in AI limitations. Months below a 90% valid-trip rate trigger a pause rule. |
| **Geographic fairness** | Low yellow-taxi volume in outer boroughs reflects service design (green taxis and app-based services serve those areas), not low need. Dashboard 6 labels trip volume as a *demand proxy* and lists the extra data needed (FHV trips, wait times, population, transit access) before any "underserved" conclusion. Rankings never compare boroughs on volume alone without this caveat. |
| **Proxy versus measured fact** | The metric catalogue has an `is_proxy` flag. Tip rate (card only), trips per active hour (demand intensity, not utilisation) and est_co2_kg (0.40 kg/mile, ignores vehicle type and empty miles) are labelled as proxies or estimates in Superset tooltips and AI provenance. |
| **Privacy** | The data has no rider or driver identity. The assistant refuses identity, earnings and individual-level questions. |
