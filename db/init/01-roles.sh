#!/bin/bash
# Chạy một lần khi volume Postgres rỗng. Tạo vai trò, database và schema theo docs/ARCHITECTURE.md.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username postgres <<SQL
CREATE ROLE cdc_user WITH LOGIN REPLICATION PASSWORD '${CDC_PASSWORD}';
CREATE ROLE ingest_user WITH LOGIN PASSWORD '${INGEST_DB_PASSWORD}';
CREATE ROLE app_user WITH LOGIN PASSWORD '${APP_DB_PASSWORD}';
CREATE ROLE agent_user WITH LOGIN PASSWORD '${AGENT_DB_PASSWORD}';
CREATE ROLE litellm_user WITH LOGIN PASSWORD '${LITELLM_DB_PASSWORD}';
CREATE ROLE airflow_user WITH LOGIN PASSWORD '${AIRFLOW_DB_PASSWORD}';
CREATE ROLE langfuse_user WITH LOGIN PASSWORD '${LANGFUSE_DB_PASSWORD}';
CREATE DATABASE day28 OWNER postgres;
CREATE DATABASE agent OWNER agent_user;
CREATE DATABASE litellm OWNER litellm_user;
CREATE DATABASE airflow OWNER airflow_user;
CREATE DATABASE langfuse OWNER langfuse_user;
SQL

psql -v ON_ERROR_STOP=1 --username postgres --dbname day28 <<SQL
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA crm;
CREATE SCHEMA erp;
CREATE SCHEMA serving;
GRANT CONNECT ON DATABASE day28 TO cdc_user, ingest_user, app_user;
GRANT USAGE ON SCHEMA crm, erp TO cdc_user, ingest_user;
GRANT USAGE ON SCHEMA serving TO app_user;
SQL
echo "init-roles-ok"
