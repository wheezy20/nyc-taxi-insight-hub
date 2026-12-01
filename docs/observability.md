# Observability and backup (optional `ops` profile)

The core platform (Postgres, MinIO, Airflow, Superset, assistant) starts with `docker compose up -d`, the same as before. This document covers an optional layer that adds infrastructure metrics, a Grafana dashboard and a daily warehouse backup. It only starts when you ask for it:

```bash
docker compose --profile ops up -d
```

## What each service is for

| Service | Image (pinned) | Port | Purpose |
|---|---|---|---|
| `prometheus` | `prom/prometheus:v3.5.0` | 9090 | Scrapes and stores metrics (15 days or 1 GB, whichever is reached first). Config: `infra/prometheus/prometheus.yml`, recording rules: `infra/prometheus/rules.yml`. |
| `postgres-exporter` | `prometheuscommunity/postgres-exporter:v0.17.1` | (internal 9187) | Turns Postgres statistics (connections, database size, commits and rollbacks, locks) into Prometheus metrics. Connects as a read-only `monitoring` role. |
| `cadvisor` | `ghcr.io/google/cadvisor:v0.53.0` (multi-arch, native arm64) | (internal 8080) | CPU and memory per container, read from the Docker VM's cgroups. |
| `grafana` | `grafana/grafana:12.1.1` | 3000 | Dashboards. The Prometheus datasource and the **Platform health** dashboard are provisioned from `infra/grafana/` and open as the home page. |
| `backup` | `postgres:16` (same image as the database) | none | Runs `pg_dump` of `warehouse` every day at `BACKUP_HOUR_UTC` (default 02:00 UTC) into the `pg_backups` volume and keeps the newest `BACKUP_RETENTION` dumps (default 7). Script: `infra/backup/backup.sh`. |

### Platform health dashboard

Grafana at http://localhost:3000 (login `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD`), folder **NYC Taxi Insight Hub**.

* **Overview:** Postgres up, scrape targets up, running compose containers, total Postgres connections, warehouse size, total container memory.
* **Containers per service:** CPU (cores) and working-set memory per compose service, plus memory used as a share of each service's `mem_limit`. Above 90% means the service is close to an OOM kill.
* **Postgres:** connections by database and by state (against `max_connections`), database size over time, and transaction rate (commits plus rollbacks per second) per database.

### Why the container metrics need a lookup join

On Docker Desktop with the containerd image store (the default in current versions), cAdvisor cannot resolve container names. Its Docker handler fails with `failed to identify the read-write layer ID`, so it only exports raw cgroup ids such as `/docker/<container id>`. To get service names, Prometheus also discovers the running compose containers through the Docker API (`docker_sd_configs`, a `containers` job whose only stored series is `up`, labelled with `container_id` and `service`). The recording rules in `rules.yml` join the cAdvisor series to those labels and produce `service:container_cpu_usage_cores:rate2m`, `service:container_memory_working_set_bytes` and `service:container_spec_memory_limit_bytes`. The dashboard uses only these recorded series.

## Why it is behind a profile

* **The core stack stays exactly as it was.** Without `--profile ops`, Compose ignores these five services. The resolved configuration (`docker compose config`) is byte-for-byte the same as before the layer was added.
* **Memory budget.** The project runs on a 16 GB iMac with a Docker VM of about 7.6 GB, and the core stack already uses about 4 GB at rest. The ops services have conservative limits (Prometheus 384 MB, Grafana and cAdvisor 256 MB each, backup 256 MB, exporter 64 MB; about 1.2 GB in the worst case). Measured use was about 175 MB in total. You can still leave them off during a demo, or when Ollama and a dbt full refresh are running at the same time.
* **Privileges.** cAdvisor runs privileged with the Docker VM's root filesystem mounted read-only, and Prometheus reads the Docker socket. That is normal for host monitoring but more than the core platform needs, so it is opt-in.
* **It is not part of the assessed data path.** Nothing in ingestion, dbt, Superset or the assistant depends on these services.

## How it complements `analytics.pipeline_health`

The two layers answer different questions and do not overlap:

| | `analytics.pipeline_health` (core) | `ops` profile (this layer) |
|---|---|---|
| Question | Is the **data** trustworthy and current? | Is the **platform** healthy, and can we recover it? |
| Signals | Data freshness days, source lag months, volume vs prior month, rejected-row rate, dbt test pass rate | Container CPU and memory vs limits, Postgres up, connections, database size, transaction rate, daily dumps |
| Granularity | One row per signal per pipeline run (monthly) | Every 15 to 30 seconds, continuously |
| Written by | Airflow `record_signals` task and failure callback | Prometheus scraping exporters |
| Read by | Superset Dashboard 5, the assistant (via the analytics schema) | Grafana, Prometheus UI |

Some examples of how they work together:

* A `volume_vs_prior_pct` alert in `pipeline_health` could be a real demand drop or a partial load. If Grafana shows the Airflow scheduler hitting its memory limit, or the Postgres connection count flat at the limit during the run, it is a platform problem, not a data problem.
* A slow `dbt_run_core` run appears in Airflow as long task duration. Grafana shows whether Postgres CPU was saturated or the warehouse grew unexpectedly (database size panel).
* `pipeline_health` can show that a bad load was published. The daily dump in `pg_backups` provides a restore point from before that run, alongside the existing idempotent month-replace and `force_reload`.

## Setup

1. **Add the new variables to `.env`.** They are documented in `.env.example` under *Optional ops profile*: `PG_MONITOR_PASSWORD`, `GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD`, `BACKUP_HOUR_UTC`, `BACKUP_RETENTION`. Before you add them, the core stack still runs unchanged. The defaults are an empty monitoring password (the exporter will report `pg_up 0`), and `admin`/`admin` for Grafana, which asks you to change the password on first login.

2. **Create the monitoring role (once).** The `pg_data` volume already exists, so `infra/postgres/init/` will not run again. The role script is kept in `infra/postgres/manual/` and is idempotent, so you can rerun it, for example to rotate the password:

   ```bash
   set -a; . ./.env; set +a
   docker compose exec -T postgres psql -U "$POSTGRES_SUPERUSER" -d postgres \
     -v monitor_password="$PG_MONITOR_PASSWORD" < infra/postgres/manual/10_monitoring_role.sql
   ```

   The role is `LOGIN`, not superuser, connection limit 3, read-only transactions, a 5-second statement timeout, and membership of **`pg_monitor` only**. It has no `CONNECT` on `warehouse` and no schema or table grants. The exporter connects to the default `postgres` database, and `pg_stat_database` and `pg_database_size()` still report `warehouse`.

3. **Start the layer:** `docker compose --profile ops up -d`

4. **Check:**

   ```bash
   curl -s localhost:9090/api/v1/targets | jq -r '.data.activeTargets[] | "\(.labels.job)\t\(.labels.instance)\t\(.health)"'
   open http://localhost:3000            # Platform health dashboard
   ```

## Backups

```bash
# Manual dump now (also prunes to the newest BACKUP_RETENTION)
docker compose --profile ops exec backup bash /usr/local/bin/backup.sh once

# List dumps
docker compose --profile ops exec backup ls -lh /backups

# Copy one out of the volume
docker compose --profile ops cp backup:/backups/warehouse_<timestamp>.dump ./

# Restore into a scratch database to test it (never over the live warehouse while services are running)
set -a; . ./.env; set +a
docker compose exec postgres createdb -U "$POSTGRES_SUPERUSER" warehouse_restore_test
docker compose --profile ops exec backup pg_restore -d warehouse_restore_test --no-owner /backups/warehouse_<timestamp>.dump
```

* Dumps are custom-format (`pg_dump -Fc`, gzip level 6). At the 10% sample the 4.1 GB warehouse dumps to about 430 MB in about 40 seconds, so 7 dumps take about 3 GB in the Docker VM.
* A dump is written to a `.partial` file and renamed only on success, so failed runs never replace good backups during pruning.
* Scope: the `warehouse` database only. The `airflow` and `superset` metadata databases are rebuilt by `airflow-init` and `setup_superset.py`, and raw files stay in MinIO.
* Limitation: the volume lives on the same Docker VM disk as `pg_data`, so it protects against bad loads and accidental drops, not against losing the machine. Copy dumps off the machine (`docker compose cp`) for that.

## Stopping and removing

```bash
docker compose --profile ops stop prometheus postgres-exporter cadvisor grafana backup
docker compose --profile ops rm -f prometheus postgres-exporter cadvisor grafana backup
# volumes prometheus_data, grafana_data and pg_backups are kept unless removed explicitly
```

## Known limitations

* The cAdvisor workaround targets Docker Desktop (cgroup ids `/docker/<id>`). On a plain Linux host with systemd cgroups the ids look like `/system.slice/docker-<id>.scope`, and the regex in `rules.yml` would need adjusting.
* There is no alerting (Alertmanager). The dashboard is for inspection, and `pipeline_health` remains the alerting path for data issues.
* The `containers` discovery job lists compose containers from any project running on the same Docker engine.
