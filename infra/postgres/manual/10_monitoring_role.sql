-- Read-only monitoring role for postgres-exporter (optional "ops" profile).
--
-- This is NOT in infra/postgres/init/ on purpose: the pg_data volume already
-- exists, so init scripts never rerun, and this script needs a psql variable.
-- It is idempotent: safe to run any number of times (it creates the role once
-- and resets the password on every run).
--
-- Run it manually, as the bootstrap superuser, after setting PG_MONITOR_PASSWORD in .env:
--
--   set -a; . ./.env; set +a
--   docker compose exec -T postgres psql -U "$POSTGRES_SUPERUSER" -d postgres \
--     -v monitor_password="$PG_MONITOR_PASSWORD" < infra/postgres/manual/10_monitoring_role.sql
--
-- Privileges: membership of pg_monitor only. No CONNECT on warehouse, no schema
-- USAGE, no table SELECT. The exporter connects to the default "postgres"
-- database (which keeps the stock PUBLIC CONNECT); pg_stat_database and
-- pg_database_size() still report every database, including warehouse.

\set ON_ERROR_STOP on

SELECT 'CREATE ROLE monitoring LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'monitoring')
\gexec

ALTER ROLE monitoring WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
  CONNECTION LIMIT 3 PASSWORD :'monitor_password';

ALTER ROLE monitoring SET default_transaction_read_only = on;
ALTER ROLE monitoring SET statement_timeout = '5s';

GRANT pg_monitor TO monitoring;

-- Show the result
SELECT r.rolname, r.rolsuper, r.rolcanlogin, r.rolconnlimit,
       array(SELECT b.rolname FROM pg_auth_members m JOIN pg_roles b ON b.oid = m.roleid
             WHERE m.member = r.oid) AS member_of
FROM pg_roles r WHERE r.rolname = 'monitoring';
