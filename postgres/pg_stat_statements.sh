#!/bin/sh
set -eu

# ── Query statistics ───────────────────────────────────────────
# Usage: pg_stat_statements.sh
#
# pg_stat_statements, which docker-compose.yml loads through
# shared_preload_libraries, adds up the time of every statement the server
# runs, per query with its values taken out. This creates its view, in the
# postgres database rather than the app's: only a superuser may create the
# extension, and a dump of the app's database that named it would no longer
# load as the app's role (backups/restore.sh). The view shows the statements of
# every database all the same.
#
# It runs in the postgres container from /docker-entrypoint-initdb.d when the
# data volume is created. On an existing volume, run it once:
#   docker compose exec postgres /docker-entrypoint-initdb.d/pg_stat_statements.sh
#
# The slowest queries in total, as the superuser:
#   docker compose exec postgres sh -c 'PGOPTIONS="-c search_path=pg_catalog" \
#     psql -X -U "$POSTGRES_USER" -d postgres -c "SELECT calls,
#       round(total_exec_time) AS total_ms, round(mean_exec_time) AS mean_ms,
#       left(query, 120) AS query FROM public.pg_stat_statements
#       ORDER BY total_exec_time DESC LIMIT 20"'
# SELECT public.pg_stat_statements_reset() starts the counts over.
# ───────────────────────────────────────────────────────────────

# Names are looked up in pg_catalog only, as in every superuser session (see
# postgres/app_db_role.sh), so the schema is named.
PGOPTIONS="-c search_path=pg_catalog" \
    psql -X -q -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:?POSTGRES_USER must be set}" \
    --dbname postgres -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements SCHEMA public"
echo "[$(date)] pg_stat_statements is installed in the postgres database."
