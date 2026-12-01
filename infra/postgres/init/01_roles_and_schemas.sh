#!/bin/bash
# Runs once on first Postgres start. Creates metadata DBs, medallion schemas
# and least-privilege roles (Q11).
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname warehouse <<-EOSQL
  -- Service metadata databases
  CREATE ROLE ${AIRFLOW_DB_USER} LOGIN PASSWORD '${AIRFLOW_DB_PASSWORD}';
  CREATE DATABASE airflow OWNER ${AIRFLOW_DB_USER};
  CREATE ROLE ${SUPERSET_DB_USER} LOGIN PASSWORD '${SUPERSET_DB_PASSWORD}';
  CREATE DATABASE superset OWNER ${SUPERSET_DB_USER};

  -- Warehouse roles
  CREATE ROLE loader          LOGIN PASSWORD '${LOADER_PASSWORD}';
  CREATE ROLE transformer     LOGIN PASSWORD '${TRANSFORMER_PASSWORD}';
  CREATE ROLE superset_reader LOGIN PASSWORD '${SUPERSET_READER_PASSWORD}';
  CREATE ROLE ai_reader       LOGIN PASSWORD '${AI_READER_PASSWORD}';

  REVOKE ALL ON DATABASE warehouse FROM PUBLIC;
  REVOKE CREATE ON SCHEMA public FROM PUBLIC;
  GRANT CONNECT ON DATABASE warehouse TO loader, transformer, superset_reader, ai_reader;
  -- dbt incremental models stage changes in temp tables
  GRANT TEMPORARY ON DATABASE warehouse TO transformer;

  -- Medallion schemas (+ ops for manifests and operational signals)
  CREATE SCHEMA bronze    AUTHORIZATION loader;
  CREATE SCHEMA ops       AUTHORIZATION loader;
  CREATE SCHEMA silver    AUTHORIZATION transformer;
  CREATE SCHEMA gold      AUTHORIZATION transformer;
  CREATE SCHEMA analytics AUTHORIZATION transformer;

  -- dbt reads bronze and ops (for reconciliation / freshness), never writes them
  GRANT USAGE ON SCHEMA bronze, ops TO transformer;
  ALTER DEFAULT PRIVILEGES FOR ROLE loader IN SCHEMA bronze GRANT SELECT ON TABLES TO transformer;
  ALTER DEFAULT PRIVILEGES FOR ROLE loader IN SCHEMA ops    GRANT SELECT ON TABLES TO transformer;

  -- BI and AI see ONLY the published analytics schema
  GRANT USAGE ON SCHEMA analytics TO superset_reader, ai_reader;
  ALTER DEFAULT PRIVILEGES FOR ROLE transformer IN SCHEMA analytics
    GRANT SELECT ON TABLES TO superset_reader, ai_reader;

  -- AI service account guardrails at the database level
  ALTER ROLE ai_reader SET default_transaction_read_only = on;
  ALTER ROLE ai_reader SET statement_timeout = '10s';
  ALTER ROLE ai_reader SET search_path = analytics;
  ALTER ROLE superset_reader SET default_transaction_read_only = on;
  ALTER ROLE superset_reader SET statement_timeout = '60s';
EOSQL

echo "Roles and schemas created."
