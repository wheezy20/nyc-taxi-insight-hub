FROM apache/superset:4.1.1
USER root
# Superset 4.1 images no longer bundle the Postgres driver
RUN pip install --no-cache-dir psycopg2-binary==2.9.10
USER superset
