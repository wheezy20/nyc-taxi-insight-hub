"""
NYC Taxi Insight Hub: monthly pipeline (Q5).

check_source -> land_to_minio -> load_bronze -> dbt_source_freshness -> dbt_run_core
  -> dbt_test_core -> record_signals -> publish_analytics -> dbt_docs -> notify

Scheduling: runs on the 15th of each month and processes the month published by TLC, which is
two months before the logical date (TLC lag). Manual runs and backfills pass months explicitly:
    Trigger DAG w/ config  ->  {"months": ["2025-02", "2025-03"]}

Safety:
  * max_active_runs=1  -> two monthly runs can never overlap (no concurrent writes to bronze).
  * catchup=False      -> unpausing the DAG does not trigger years of historic runs.
  * Every task is idempotent: landing skips identical files, bronze replaces a month in one
    transaction, dbt incremental models rebuild only changed months. After a partial failure,
    clear the failed task (or the whole run) and re-run; completed work is not duplicated.
  * Publish gate: the analytics schema (the only thing BI and AI can see) is rebuilt ONLY if
    the core dbt tests pass. A failing test leaves yesterday's trusted analytics in place.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from airflow.decorators import dag, task
from airflow.exceptions import AirflowFailException
from airflow.models.param import Param
from airflow.operators.bash import BashOperator
from airflow.operators.python import get_current_context

log = logging.getLogger("nyc_taxi_pipeline")
DBT = "cd /opt/dbt && dbt {cmd} --profiles-dir . --target-path target"


def on_failure_alert(context):
    """Alert hook. Logs loudly and records the failure in ops; swap in Slack/email via webhook."""
    ti = context["task_instance"]
    msg = (f"ALERT: task {ti.task_id} failed in run {context['run_id']} "
           f"(try {ti.try_number}). Log: {ti.log_url}")
    log.error(msg)
    try:
        from include import ingest
        with ingest.pg() as conn, conn.cursor() as cur:
            ingest.ensure_tables(cur)
            cur.execute("""insert into ops.pipeline_run_signals (run_id, signal, value, status, detail)
                           values (%s, %s, 1, 'alert', %s)
                           on conflict (run_id, signal) do update set detail = excluded.detail, recorded_at = now()""",
                        (context["run_id"], f"task_failed:{ti.task_id}", msg))
    except Exception as e:  # alerting must never raise
        log.error("could not record alert: %s", e)


def sla_miss_alert(dag, task_list, blocking_task_list, slas, blocking_tis):
    log.error("SLA MISSED for tasks: %s", task_list)


default_args = {
    "owner": "data-platform",
    "retries": 2,
    "retry_delay": timedelta(minutes=2),
    "retry_exponential_backoff": True,
    "on_failure_callback": on_failure_alert,
}


@dag(
    dag_id="nyc_taxi_monthly_pipeline",
    description="TLC Yellow Taxi: ingest -> bronze -> dbt silver/gold -> tests -> publish analytics",
    schedule="0 6 15 * *",
    start_date=datetime(2025, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    sla_miss_callback=sla_miss_alert,
    tags=["nyc-taxi", "medallion", "dbt"],
    params={
        "months": Param([], type="array", description="Months to (re)process as YYYY-MM. Empty = scheduled month."),
        "force_reload": Param(False, type="boolean", description="Reload bronze even if the file is unchanged."),
    },
    doc_md=__doc__,
)
def nyc_taxi_monthly_pipeline():

    @task
    def resolve_months() -> list[str]:
        ctx = get_current_context()
        months = ctx["params"].get("months") or []
        if not months:
            ld = ctx["logical_date"]
            y, m = ld.year, ld.month - 2
            if m <= 0:
                y, m = y - 1, m + 12
            months = [f"{y:04d}-{m:02d}"]
        log.info("Months to process: %s", months)
        return months

    @task
    def check_source(months: list[str]) -> list[str]:
        """Fail early (and retry later) if TLC has not published the file yet."""
        import requests
        from include.ingest import BASE_URL, HEADERS
        missing = []
        for mth in months:
            url = f"{BASE_URL}/yellow_tripdata_{mth}.parquet"
            code = requests.head(url, headers=HEADERS, timeout=30).status_code
            log.info("Source check %s -> HTTP %s", url, code)
            if code != 200:
                missing.append(mth)
        if missing:
            raise AirflowFailException(f"Source files not published yet: {missing}")
        return months

    @task
    def refresh_zone_lookup():
        from include import ingest
        return ingest.ingest_zones()["row_count_loaded"]

    @task(max_active_tis_per_dag=2)
    def land_to_minio(month: str) -> dict:
        from include import ingest
        y, m = map(int, month.split("-"))
        return ingest.land_month(y, m)

    @task(max_active_tis_per_dag=1)
    def load_bronze(month: str) -> dict:
        from include import ingest
        ctx = get_current_context()
        y, m = map(int, month.split("-"))
        rec = ingest.ingest_month(y, m, force=bool(ctx["params"].get("force_reload")))
        return {k: rec.get(k) for k in ("source_month", "status", "row_count_source", "row_count_loaded",
                                         "new_columns", "batch_id")}

    dbt_freshness = BashOperator(
        task_id="dbt_source_freshness",
        bash_command=DBT.format(cmd="source freshness"),
        append_env=True,
    )
    dbt_run_core = BashOperator(
        task_id="dbt_run_core",
        bash_command=DBT.format(cmd="build --select resource_type:seed") + " && "
                     + DBT.format(cmd="run --exclude analytics"),
        append_env=True,
    )
    dbt_test_core = BashOperator(
        task_id="dbt_test_core",
        bash_command=DBT.format(cmd="test --exclude analytics"),
        append_env=True,
    )

    @task(trigger_rule="all_done")
    def record_signals() -> dict:
        from include import signals
        return signals.compute_and_record(get_current_context()["run_id"])

    publish = BashOperator(
        task_id="publish_analytics",
        bash_command=DBT.format(cmd="build --select analytics metric_catalogue"),
        append_env=True,
        trigger_rule="none_failed",      # never publish if core tests failed
        sla=timedelta(hours=2),
    )
    docs = BashOperator(
        task_id="dbt_docs_generate",
        bash_command=DBT.format(cmd="docs generate"),
        append_env=True,
        retries=0,
    )

    @task(trigger_rule="all_done")
    def notify(loads: list[dict], sig: dict):
        ctx = get_current_context()
        dr = ctx["dag_run"]
        states = {ti.task_id: ti.state for ti in dr.get_task_instances()}
        failed = [t for t, s in states.items() if s == "failed"]
        lines = [f"Run {dr.run_id}: {'FAILED' if failed else 'SUCCESS'}"]
        for rec in loads or []:
            lines.append(f"  {rec['source_month']}: {rec['status']} "
                         f"({rec['row_count_loaded']} of {rec['row_count_source']} rows, drift={rec['new_columns']})")
        for name, s in (sig or {}).items():
            lines.append(f"  signal {name}: {s['value']} [{s['status']}]")
        if failed:
            lines.append(f"  failed tasks: {failed}")
        report = "\n".join(lines)
        log.info("PIPELINE REPORT\n%s", report)
        if failed:
            # keep the DAG run red so a broken month is never mistaken for a good one
            raise AirflowFailException(report)
        return report

    months = resolve_months()
    checked = check_source(months)
    zones = refresh_zone_lookup()
    landed = land_to_minio.expand(month=checked)
    loads = load_bronze.expand(month=checked)
    landed >> loads
    [loads, zones] >> dbt_freshness >> dbt_run_core >> dbt_test_core
    sig = record_signals()
    dbt_test_core >> sig >> publish >> docs
    dbt_test_core >> publish            # publish gate: direct dependency on the tests
    report = notify(loads, sig)
    docs >> report


nyc_taxi_monthly_pipeline()
