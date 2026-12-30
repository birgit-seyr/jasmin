#!/usr/bin/env bash
# =============================================================================
# upgrade_postgres.sh — move the database to the Postgres major version the
# compose file names, from the one the postgres container runs.
#
# A new major can't open the old one's data directory. This script starts the
# new version as a one-off container of the postgres service, on the service's
# new data volume, and pipes pg_dumpall from the running server straight into
# it: every database, role, password and setting, never written to disk on the
# way. It compares the two servers' row counts table by table, then switches
# the postgres service over. The old data volume stays untouched, as the way
# back.
#
# Usage, from the repo root, with the commit that names the new version
# checked out (deploy.sh stops and points here while an upgrade is pending):
#     ./scripts/upgrade_postgres.sh            then ./scripts/deploy.sh
#     ./scripts/upgrade_postgres.sh --check    exit 0 unless an upgrade is pending;
#                                              names an old volume still there
# Pending means: an older Postgres data volume of the project exists, and the
# volume the compose file names doesn't hold the copy yet (the script marks it
# once the row counts matched), or holds one while the postgres service runs an
# older major: after a way back, that copy is out of date. Until then, nothing
# may start the postgres service from this compose file — it would serve an
# empty or an outdated database.
# For the dev stack (the env file the Makefile hands compose too):
#     COMPOSE_FILE=docker-compose.dev.yml COMPOSE_ENV_FILES=.env.dev ./scripts/upgrade_postgres.sh
#     then make dev-up
#
# The services that write to the database (backend, huey, glitchtip-web,
# backup), as far as they run, are stopped from the copy until deploy.sh
# starts the new release. It builds, tries the migrations and snapshots
# first; to shorten that, warm the build cache beforehand under a tag no
# service runs (IMAGE_TAG=prebuild docker compose build --pull). A bare
# `docker compose build` moves the running tag to the untried build. A
# failure before the switch removes the new volume and starts them again on
# the old server.
#
# The way back, until the new server is confirmed and the old volume removed;
# whatever was written since the upgrade is lost there. From the repo root:
#   1. Save your super-admin allowlist and put the tracked file back, so the
#      checkout can go on: cp nginx/super_admin_allowlist/super_admin_allowed_ips.conf
#      ~/allowlist.live, then git checkout -- that file.
#   2. git checkout <the commit before the upgrade>, and copy ~/allowlist.live
#      to the path that commit's compose file mounts.
#   3. docker compose up -d postgres starts the old version on the old volume.
#   4. docker volume rm the new version's volume (jasmin-platform_postgres_data_18
#      for 18). Its copy ages from here on, and the next upgrade makes a new one.
#   5. ./scripts/rollback.sh <the release before the upgrade> starts that
#      release's backend, huey, frontend and backup on it: once deploy.sh ran,
#      the images compose names are the new release's, migrated past the old
#      data. ./scripts/rollback.sh without an argument lists the releases.
#      Its readiness probe may fail until the next step.
#   6. docker compose up -d --no-deps --force-recreate gateway, since that
#      release's rollback.sh only restarts the gateway, which then lacks the
#      allowlist mount of its checkout.
# The old volume also brings back the people erased since the upgrade. So
# before step 1, while the new version still runs, write their erasures to the
# ledger: docker compose run --rm --no-deps -T backup ledger --strict
# and right after step 5 erase them again, with the command in the header of
# apps/gdpr/management/commands/replay_gdpr_deletions.py.
# Once confirmed, remove the old volume (the script prints its name): it holds
# personal data that later erasures no longer reach.
#
# It refuses to run while backups/restore.sh restores, which it would cut off
# by stopping the backup container, and when the disk Docker keeps its volumes
# on hasn't room for about twice the databases (the new cluster beside the old
# one, the load's write-ahead log, the snapshot); ALLOW_LOW_DISK=1 goes ahead.
#
# The copy loads as the superuser, so a CHECK constraint or a generated column
# that calls one of the app's own functions would run that function with the
# superuser's rights; the script refuses such a database. Indexes, foreign keys
# and triggers come after the data and run as the table's owner.
# =============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

die() { echo "❌ $*" >&2; exit 1; }
log() { echo "[upgrade-postgres] $*"; }

ONE_OFF="jasmin-postgres-upgrade"
WRITERS_ALL="backend huey glitchtip-web backup"
# Written into the new data volume once the row counts matched: the volume
# holds the copied data. Postgres ignores files beside its data directory.
MARKER=".jasmin-data-copied"

# The major of the postgres image the compose file names (postgres:18-alpine → 18).
target_major() {
    local image tag
    image="$(docker compose config --images | grep -E '^postgres:' | head -n 1 || true)"
    tag="${image#postgres:}"
    echo "${tag%%[!0-9]*}"
}

TARGET="$(target_major)"
[ -n "$TARGET" ] || die "can't read the postgres version from the compose file."
TARGET_IMAGE="$(docker compose config --images | grep -E '^postgres:' | head -n 1)"
PROJECT="$(docker compose config | sed -n 's/^name: //p' | head -n 1)"
[ -n "$PROJECT" ] || die "can't read the compose project name."
TARGET_KEY="$(docker compose config --volumes | grep -E '^postgres_data' | head -n 1 || true)"
[ -n "$TARGET_KEY" ] || die "the compose file names no postgres_data volume."
TARGET_VOLUME="${PROJECT}_${TARGET_KEY}"

# Whether the target volume holds data this script copied. Inspected first:
# a docker run on a volume that doesn't exist would create it, without the
# labels compose wants on its own volumes.
target_has_copy() {
    docker volume inspect "$TARGET_VOLUME" > /dev/null 2>&1 || return 1
    docker run --rm --network none -v "${TARGET_VOLUME}:/v:ro" --entrypoint test \
        "$TARGET_IMAGE" -f "/v/${MARKER}"
}

# The project's other Postgres data volumes, e.g. the one of the major before.
OTHER_VOLUMES="$(docker volume ls -q \
    | grep -E "^${PROJECT}_postgres_data(_[A-Za-z0-9_]+)?\$" \
    | grep -vxF "$TARGET_VOLUME" || true)"

# The postgres service's own container, not a one-off of it.
OLD_CID="$(docker ps -a -q \
    --filter "label=com.docker.compose.project=${PROJECT}" \
    --filter "label=com.docker.compose.service=postgres" \
    --filter "label=com.docker.compose.oneoff=False" | head -n 1)"
CURRENT=""
if [ -n "$OLD_CID" ]; then
    CURRENT="$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$OLD_CID" \
        | sed -n 's/^PG_MAJOR=//p')"
fi

# An upgrade is pending while an older data volume exists and the target one
# doesn't hold the copy: a postgres container started from this compose file in
# between runs on an empty database. The volumes decide that, since anything
# that recreates the container changes what it runs. A copy beside a container
# of an older major is one a way back left behind, older than the live data.
STALE_COPY=0
if [ -z "$OTHER_VOLUMES" ]; then
    PENDING=0
elif target_has_copy; then
    PENDING=0
    if [ -n "$CURRENT" ] && [ "$CURRENT" -lt "$TARGET" ]; then
        PENDING=1
        STALE_COPY=1
    fi
else
    PENDING=1
fi
OUTDATED="${TARGET_VOLUME} holds a copy from an earlier upgrade, while the live database runs Postgres ${CURRENT}: whatever was written since is missing from it. Remove it (docker volume rm ${TARGET_VOLUME})"

if [ "${1:-}" = "--check" ]; then
    if [ "$PENDING" = "0" ]; then
        # A full copy of the database from another major: nothing else says
        # that it is still there. Named only while the service runs this
        # major, so the live volume is never the one named.
        [ -z "$OTHER_VOLUMES" ] || [ "$CURRENT" != "$TARGET" ] \
            || log "WARN: the data of another Postgres version is still on this server, with the people erased since it was last used. If it is the one from before the upgrade, it is the way back until Postgres ${TARGET} is confirmed. Then remove it: docker volume rm $(echo "$OTHER_VOLUMES" | tr '\n' ' ')"
        exit 0
    fi
    if [ "$STALE_COPY" = "1" ]; then
        echo "${OUTDATED}, run ./scripts/upgrade_postgres.sh, then deploy again." >&2
    else
        echo "The data is still in $(echo "$OTHER_VOLUMES" | tr '\n' ' ')and not yet copied into ${TARGET_VOLUME} for Postgres ${TARGET}. Run ./scripts/upgrade_postgres.sh first, which copies it over, then deploy again." >&2
    fi
    exit 1
fi

[ "$PENDING" = "1" ] || { log "the data is already in ${TARGET_VOLUME} for Postgres ${TARGET}; nothing to do."; exit 0; }

# Under deploy.sh's lock, so no deploy or rollback recreates the containers
# while the data is copied. Taken only here: deploy.sh and rollback.sh run
# --check above while they hold it. macOS has no flock, and a dev stack no
# deploys.
if command -v flock > /dev/null; then
    exec 9>"${REPO_ROOT}/.deploy.lock"
    flock -n 9 || die "a deploy or rollback is running — let it finish first."
fi

if [ -z "$CURRENT" ] || [ "$CURRENT" -ge "$TARGET" ]; then
    die "the postgres service has no container of the old version to copy from$([ -z "$CURRENT" ] || echo ": it already runs Postgres ${CURRENT}, on a database without the copied data"). It was recreated or removed from this compose file before the upgrade. The data is untouched in $(echo "$OTHER_VOLUMES" | tr '\n' ' ')— to copy it:
  1. docker compose stop, then docker compose rm -f postgres
  2. docker volume rm ${TARGET_VOLUME}, once you're sure it holds nothing you need
  3. check out the commit before the upgrade, docker compose up -d postgres
  4. check out this commit again and run this script."
fi

[ "$STALE_COPY" = "0" ] || die "${OUTDATED}, then run this again. Nothing changed."
# An attempt that was killed leaves its one-off container, which holds the
# volume. An empty volume is fine: any docker compose run of a service that
# depends on postgres creates it.
docker rm -f "$ONE_OFF" > /dev/null 2>&1 || true
if docker volume inspect "$TARGET_VOLUME" > /dev/null 2>&1 \
    && [ -n "$(docker run --rm --network none -v "${TARGET_VOLUME}:/v:ro" --entrypoint find \
        "$TARGET_IMAGE" /v -name PG_VERSION)" ]; then
    die "the volume ${TARGET_VOLUME} already holds a database, probably from an attempt that stopped. Once you are sure it holds nothing you need: docker volume rm ${TARGET_VOLUME}, then run this again."
fi

log "upgrading from Postgres ${CURRENT} to ${TARGET}"
docker start "$OLD_CID" > /dev/null
OLD_VOLUME="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' "$OLD_CID")"
[ -n "$OLD_VOLUME" ] || die "the postgres container has no volume at /var/lib/postgresql/data."

# Only the writers that run now are stopped, and only those started again.
RUNNING="$(docker compose ps --status running --services)"
WRITERS=""
for service in $WRITERS_ALL; do
    if grep -qx "$service" <<< "$RUNNING"; then
        WRITERS="$WRITERS $service"
    fi
done
SERVICES="$(docker compose config --services)"

# Superuser sessions name nothing outside pg_catalog unqualified, so nothing
# the app's role created can stand in for a catalog object.
old_psql() {
    docker exec -i -e PGOPTIONS="-c search_path=pg_catalog" "$OLD_CID" \
        sh -c 'psql -X -q -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"' sh "$1"
}
new_psql() {
    docker exec -i -e PGOPTIONS="-c search_path=pg_catalog" "$ONE_OFF" \
        sh -c 'psql -X -q -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"' sh "$1"
}

DATABASES_SQL="SELECT datname FROM pg_database WHERE datallowconn AND datname <> 'template1' ORDER BY 1;"
# Counted by the server itself, so the two lists compare line by line. A
# count(*) runs no function of the table's owner. One statement per table
# (\gexec): each locks its table and every index of it until it ends, and a
# single statement over all tenants' tables would need more locks than the
# server has room for.
ROW_COUNTS_SQL="
SELECT format('SELECT format(''%%s.%%s %%s'', %L, %L, count(*)) FROM %I.%I',
    n.nspname, c.relname, n.nspname, c.relname)
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r'
  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname NOT LIKE 'pg\_%'
ORDER BY n.nspname, c.relname
\gexec"
UNSAFE_FUNCTIONS_SQL="
SELECT DISTINCT format('%s uses %s', d.classid::regclass, d.refobjid::regprocedure)
FROM pg_depend d
JOIN pg_proc p ON p.oid = d.refobjid
WHERE d.refclassid = 'pg_proc'::regclass
  AND p.pronamespace <> 'pg_catalog'::regnamespace
  AND (
      (d.classid = 'pg_constraint'::regclass
       AND EXISTS (SELECT 1 FROM pg_constraint c WHERE c.oid = d.objid AND c.contype = 'c'))
      OR (d.classid = 'pg_attrdef'::regclass
          AND EXISTS (SELECT 1 FROM pg_attrdef a
                      JOIN pg_attribute att ON att.attrelid = a.adrelid AND att.attnum = a.adnum
                      WHERE a.oid = d.objid AND att.attgenerated <> ''))
  );"

DATABASES="$(old_psql postgres <<< "$DATABASES_SQL")"
for database in $DATABASES; do
    unsafe="$(old_psql "$database" <<< "$UNSAFE_FUNCTIONS_SQL")"
    [ -z "$unsafe" ] || die "in ${database}, a CHECK constraint or a generated column calls a function outside pg_catalog, which the superuser's load would run with its rights:
${unsafe}
Nothing changed."
done

if grep -qx backup <<< "$SERVICES"; then
    # backups/restore.sh holds this lock while it runs, inside the backup
    # container this script stops. Busybox's flock can't tell a held lock from
    # one it couldn't check, so both stop the upgrade.
    docker compose run --rm --no-deps -T --entrypoint flock backup \
        -n /backups/.restore.lock true > /dev/null 2>&1 \
        || die "a database restore is running (or its lock /backups/.restore.lock couldn't be checked). Let backups/restore.sh finish first; nothing changed."
fi

# The room on the disk Docker keeps its volumes on, which the live server
# shares. A value that can't be measured (Docker Desktop keeps them in a VM)
# lets the upgrade go on with a warning.
DATA_KB="$(old_psql postgres <<< "SELECT (sum(pg_database_size(datname)) / 1024)::bigint FROM pg_database;")"
FREE_KB="$(df -Pk "$(docker info -f '{{.DockerRootDir}}')" 2> /dev/null | awk 'NR == 2 { print $4 }' || true)"
case "${DATA_KB}:${FREE_KB}" in
    *[!0-9:]* | :* | *:)
        log "WARN: can't measure the free space for the copy; going on unchecked"
        ;;
    *)
        NEEDED_KB=$((2 * DATA_KB))
        if [ "$FREE_KB" -lt "$NEEDED_KB" ]; then
            [ "${ALLOW_LOW_DISK:-0}" = "1" ] \
                || die "${FREE_KB} KiB free on Docker's disk; the copy needs about ${NEEDED_KB} KiB (twice the databases' ${DATA_KB} KiB). Nothing changed. Free some space, or run with ALLOW_LOW_DISK=1 when the volumes live on another disk."
            log "WARN: ${FREE_KB} KiB free, ${NEEDED_KB} KiB wanted; going on (ALLOW_LOW_DISK=1)"
        fi
        ;;
esac

if grep -qx backup <<< "$SERVICES"; then
    log "taking an encrypted snapshot first"
    docker compose run --rm --no-deps -T backup predeploy \
        || die "the snapshot failed — nothing changed. The backup output above says why."
fi

SWITCHED=0
NEW_VOLUME=""
cleanup() {
    local status=$?
    docker rm -f "$ONE_OFF" > /dev/null 2>&1 || true
    if [ "$SWITCHED" = "0" ] && [ "$status" != "0" ]; then
        [ -z "$NEW_VOLUME" ] || docker volume rm "$NEW_VOLUME" > /dev/null 2>&1 || true
        local service failed=""
        for service in $WRITERS; do
            docker compose start "$service" > /dev/null || failed="$failed $service"
        done
        if [ -z "$failed" ]; then
            echo "❌ The upgrade stopped before the switch. Postgres ${CURRENT} on ${OLD_VOLUME} serves as before, and the services that ran are started again:${WRITERS:- none}." >&2
        else
            echo "❌ The upgrade stopped before the switch. Postgres ${CURRENT} on ${OLD_VOLUME} serves as before, but these services didn't start again:${failed} — docker compose start${failed}, the error is above." >&2
        fi
    elif [ "$status" != "0" ]; then
        echo "❌ The upgrade failed after the switch. The old data is untouched in ${OLD_VOLUME}; the way back is in the header of scripts/upgrade_postgres.sh." >&2
    fi
}
trap cleanup EXIT

if [ -n "$WRITERS" ]; then
    log "stopping the services that write to the database:${WRITERS}"
    # shellcheck disable=SC2086 # a list of service names
    docker compose stop $WRITERS
fi

log "starting Postgres ${TARGET} on its own volume"
# POSTGRES_DB=postgres and no APP_DB_USER: the new server starts with only the
# superuser, and the copy brings every database and role.
NEW_VOLUME="$TARGET_VOLUME"
docker compose run -d --no-deps --name "$ONE_OFF" \
    -e POSTGRES_DB=postgres -e APP_DB_USER= postgres > /dev/null
[ -n "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Name}}{{end}}{{end}}' "$ONE_OFF")" ] \
    || die "the new container has no volume at /var/lib/postgresql; the compose file must mount the data volume there for Postgres ${TARGET}."

for _ in $(seq 1 60); do
    docker exec "$ONE_OFF" sh -c 'pg_isready -q -h 127.0.0.1 -U "$POSTGRES_USER"' && break
    sleep 1
done
docker exec "$ONE_OFF" sh -c 'pg_isready -q -h 127.0.0.1 -U "$POSTGRES_USER"' \
    || die "Postgres ${TARGET} didn't start; docker logs ${ONE_OFF} says why."

log "copying every database from Postgres ${CURRENT}"
# The superuser exists already in the new server; every other role, database
# and object comes from the dump. Its output goes nowhere: the dump's own
# queries print results, its errors still reach stderr.
# shellcheck disable=SC2016 # expanded inside the container
docker exec -e PGOPTIONS="-c search_path=pg_catalog" "$ONE_OFF" sh -c '
    set -eu -o pipefail
    PGPASSWORD="$POSTGRES_PASSWORD" pg_dumpall -h postgres -U "$POSTGRES_USER" \
        | sed "/^CREATE ROLE \"\{0,1\}$POSTGRES_USER\"\{0,1\};\$/d" \
        | psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres > /dev/null'
# shellcheck disable=SC2016 # expanded inside the container
docker exec "$ONE_OFF" sh -c 'vacuumdb -q -U "$POSTGRES_USER" --all --analyze-in-stages'

log "comparing the two servers"
[ "$(new_psql postgres <<< "$DATABASES_SQL")" = "$DATABASES" ] \
    || die "the new server doesn't hold the same databases as the old one."
for database in $DATABASES; do
    # Read before they are compared: two queries that both fail would leave two
    # empty lists, which are the same.
    old_counts="$(old_psql "$database" <<< "$ROW_COUNTS_SQL")" \
        || die "couldn't count the rows of ${database} on Postgres ${CURRENT}."
    new_counts="$(new_psql "$database" <<< "$ROW_COUNTS_SQL")" \
        || die "couldn't count the rows of ${database} on Postgres ${TARGET}."
    [ "$old_counts" = "$new_counts" ] \
        || die "the row counts of ${database} differ between the two servers."
    log "  ${database}: $(grep -c . <<< "$old_counts" || true) tables, every row count the same"
done

docker exec "$ONE_OFF" touch "/var/lib/postgresql/${MARKER}"

log "switching the postgres service to Postgres ${TARGET}"
docker stop "$ONE_OFF" > /dev/null
docker rm "$ONE_OFF" > /dev/null
SWITCHED=1
docker compose up -d --no-deps --wait postgres
# shellcheck disable=SC2016 # expanded inside the container
docker compose exec -T postgres sh -c '
    [ -z "${APP_DB_USER:-}" ] || [ ! -f /docker-entrypoint-initdb.d/app_db_role.sh ] \
        || /docker-entrypoint-initdb.d/app_db_role.sh --check'

echo ""
echo "✅ Postgres ${TARGET} runs on ${NEW_VOLUME}. The services that write to it are still stopped:"
echo "   start them with ./scripts/deploy.sh (in dev: make dev-up)."
echo "   The old data stays in ${OLD_VOLUME} as the way back (the steps are in this script's"
echo "   header). Once the new server is confirmed,"
echo "   remove it: docker volume rm ${OLD_VOLUME}"
