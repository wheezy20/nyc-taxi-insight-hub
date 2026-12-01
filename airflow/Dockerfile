FROM apache/airflow:2.10.4-python3.11

# Ingestion libraries in Airflow's own environment
RUN pip install --no-cache-dir minio==7.2.10 pyarrow==17.0.0 requests==2.32.3 psycopg2-binary==2.9.10

# dbt in an isolated venv so its dependencies never clash with Airflow's
USER root
RUN python -m venv /opt/dbt_venv && \
    /opt/dbt_venv/bin/pip install --no-cache-dir dbt-core==1.8.8 dbt-postgres==1.8.2 && \
    chown -R airflow: /opt/dbt_venv
USER airflow
ENV PATH="${PATH}:/opt/dbt_venv/bin"
