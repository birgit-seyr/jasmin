#!/usr/bin/env bash
# =============================================================================
# migration_trial.sh — run a new backend image's migrations on a copy of the
# live database, before a deploy lets them near the real one.
#
# CI migrates empty schemas only, so a migration that trips over real rows (a
# new unique constraint meeting duplicates, a NOT NULL column meeting a NULL, a
# backfill meeting a value nobody expected) would otherwise first fail halfway
# through a deploy. Here it fails on a throwaway copy, and the running release
# stays up.
#
# It copies the database of the postgres container into a sandbox postgres of
# the same image, which has no network but its own, then runs migrate_schemas
# from the given image against the copy, with the environment compose gives
# the backend service from the current .env. The copy goes straight from
# pg_dump into the sandbox and is never written outside it; the sandbox and
# its data volume are removed at the end.
#
# The copy is restored and migrated as the sandbox's superuser, so a migration
# that needs one passes here; CI's production-images job catches those.
#
# Usage, from the repo root:
#     scripts/migration_trial.sh <backend image>:<release tag> <postgres container>
#
# scripts/deploy.sh runs it after the build, before its pre-deploy snapshot
# and starting the new release. Exit status: 0 once the migrations ran on the copy, non-zero
# when they failed or the trial couldn't run.
# =============================================================================
set -euo pipefail

usage() {
    echo "usage: $0 <backend image>:<release tag> <postgres container>" >&2
    exit 2
}
[ $# -eq 2 ] || usage
# The tag names the release whose environment compose gives the trial.
case "$1" in
    *:*) ;;
    *) usage ;;
esac
IMAGE="$1"
PG_CONTAINER="$2"

SANDBOX="jasmin-migration-trial"
SANDBOX_DB="trial"
SANDBOX_USER="trial"
SANDBOX_PASSWORD="trial_$(date +%s)_$RANDOM"
# Holds the backend's secrets while it exists, so the exit trap removes it.
ENV_FILE=""

# -v: the postgres image keeps its data in an anonymous volume, which would
# otherwise outlive the container with the copy of the database in it.
cleanup() {
    if [ -n "$ENV_FILE" ]; then
        rm -f "$ENV_FILE"
    fi
    docker rm -fv "$SANDBOX" > /dev/null 2>&1 || true
}
trap cleanup EXIT

# A sandbox an aborted run left behind.
docker rm -fv "$SANDBOX" > /dev/null 2>&1 || true

# The copy lands on the disk Docker keeps its volumes on, which the live server
# shares: filling it would stop the live database. A value that can't be
# measured (Docker Desktop keeps the volumes in a VM) lets the trial go on.
DATA_KB="$(docker exec -e PGOPTIONS="-c search_path=pg_catalog" "$PG_CONTAINER" \
    sh -c 'psql -X -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT pg_database_size(current_database()) / 1024"')"
FREE_KB="$(df -Pk "$(docker info -f '{{.DockerRootDir}}')" 2> /dev/null | awk 'NR == 2 { print $4 }' || true)"
case "${DATA_KB}:${FREE_KB}" in
    *[!0-9:]* | :* | *:)
        echo "WARN: can't measure the free space for the copy; going on unchecked" >&2
        ;;
    *)
        NEEDED_KB=$((2 * DATA_KB))
        if [ "$FREE_KB" -lt "$NEEDED_KB" ]; then
            if [ "${ALLOW_LOW_DISK:-0}" != "1" ]; then
                echo "${FREE_KB} KiB free on Docker's disk; the copy needs about ${NEEDED_KB} KiB (twice the database's ${DATA_KB} KiB). Free some space, or run with ALLOW_LOW_DISK=1 when the volumes live on another disk." >&2
                # Its own status, so deploy.sh doesn't blame a migration.
                exit 3
            fi
            echo "WARN: ${FREE_KB} KiB free, ${NEEDED_KB} KiB wanted; going on (ALLOW_LOW_DISK=1)" >&2
        fi
        ;;
esac

echo "Starting a sandbox postgres for the migration trial..."
# The live postgres's shm_size: parallel queries outgrow Docker's 64 MB.
docker run -d --name "$SANDBOX" --network none --shm-size 256m \
    -e POSTGRES_DB="$SANDBOX_DB" \
    -e POSTGRES_USER="$SANDBOX_USER" \
    -e POSTGRES_PASSWORD="$SANDBOX_PASSWORD" \
    "$(docker inspect -f '{{.Config.Image}}' "$PG_CONTAINER")" > /dev/null
# Over TCP: on its first start the image runs a temporary server on the socket
# only, which answers there too, and stops it again.
for _ in $(seq 1 30); do
    if docker exec "$SANDBOX" pg_isready -h 127.0.0.1 -U "$SANDBOX_USER" -d "$SANDBOX_DB" > /dev/null 2>&1; then
        break
    fi
    sleep 1
done
docker exec "$SANDBOX" pg_isready -h 127.0.0.1 -U "$SANDBOX_USER" -d "$SANDBOX_DB" > /dev/null \
    || { echo "The sandbox postgres didn't become ready in 30 s." >&2; exit 1; }

echo "Copying the live database into the sandbox..."
# pg_dump runs as the live superuser, with names looked up in pg_catalog only:
# the app owns its database and may have put functions there. Without owners
# and grants, the copy needs none of the live roles.
docker exec -e PGOPTIONS="-c search_path=pg_catalog" "$PG_CONTAINER" \
    sh -c 'pg_dump -U "$POSTGRES_USER" --no-owner --no-privileges "$POSTGRES_DB"' \
    | docker exec -i "$SANDBOX" psql -X -q -v ON_ERROR_STOP=1 \
        -U "$SANDBOX_USER" -d "$SANDBOX_DB" > /dev/null

echo "Running the new release's migrations on the copy..."
ENV_FILE="$(mktemp)"
# What the new release's backend will run with; `env` prints it and connects
# nowhere. Under the image's own tag: the tag the services run still names the
# release before it, whose image has other values built in.
IMAGE_TAG="${IMAGE##*:}" docker compose run --rm --no-deps -T \
    --entrypoint env backend > "$ENV_FILE"
if output="$(docker run --rm \
        --network "container:${SANDBOX}" \
        --env-file "$ENV_FILE" \
        -e POSTGRES_HOST=127.0.0.1 \
        -e POSTGRES_PORT=5432 \
        -e POSTGRES_DB="$SANDBOX_DB" \
        -e POSTGRES_USER="$SANDBOX_USER" \
        -e POSTGRES_PASSWORD="$SANDBOX_PASSWORD" \
        -e SENTRY_DSN= \
        --entrypoint python "$IMAGE" manage.py migrate_schemas --noinput 2>&1)"; then
    echo "The migrations ran on a copy of the live database."
else
    echo "$output" | tail -n 60 >&2
    echo "The new release's migrations FAILED on a copy of the live database (above)." >&2
    exit 1
fi
