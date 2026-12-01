"""Airflow DAG structure tests (run where Airflow is installed, e.g. inside the airflow container)."""
import pytest

airflow = pytest.importorskip("airflow")
from airflow.models import DagBag  # noqa: E402


@pytest.fixture(scope="module")
def dag():
    import os
    bag = DagBag(dag_folder=os.path.join(os.path.dirname(__file__), "..", "..", "airflow", "dags"),
                 include_examples=False)
    assert bag.import_errors == {}
    return bag.get_dag("nyc_taxi_monthly_pipeline")


def test_no_overlapping_runs(dag):
    assert dag.max_active_runs == 1 and dag.catchup is False


def test_publish_gated_on_tests(dag):
    pub = dag.get_task("publish_analytics")
    assert "dbt_test_core" in pub.upstream_task_ids
    assert pub.trigger_rule == "none_failed"


def test_order(dag):
    order = [t.task_id for t in dag.topological_sort()]
    for a, b in [("check_source", "load_bronze"), ("load_bronze", "dbt_run_core"),
                 ("dbt_run_core", "dbt_test_core"), ("dbt_test_core", "publish_analytics")]:
        assert order.index(a) < order.index(b)


def test_retries(dag):
    assert all(t.retries >= 1 for t in dag.tasks if t.task_id != "dbt_docs_generate")
