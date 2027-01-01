#!/usr/bin/env bash
# =============================================================================
# deploy.sh — first-deploy (and redeploy) orchestrator. Run from the repo root
# on the server, as the non-root user (must be in the 'docker' group).
#
# It:
#   1. validates .env (exists, no CHANGE_ME left, required vars set, no secret
#      under 32 characters) and, with APP_DB_USER set, that the app's database
#      role owns the database
#   2. issues the wildcard TLS cert if it isn't in the volume yet
#   3. pulls the newest build of every image tag and builds the images under
#      a release tag (scripts/rollback.sh)
#   4. runs the new migrations on a copy of the database
#      (scripts/migration_trial.sh), takes an encrypted snapshot of it, then
#      runs them on the live database while the release before still serves: a
#      failed trial or snapshot stops the deploy before anything changes, a
#      failed migration before the switch
#   5. moves the tag the services run to the release, brings up the core
#      stack and Uptime Kuma, and GlitchTip once its database exists
#   6. waits for the backend to report healthy (a first deploy migrates here)
#   7. prunes untagged images and build cache unused for 7 days; the release
#      tags keep the images scripts/rollback.sh switches back to
#   8. smoke-tests readiness over HTTPS: https://<domain>/health/ready/ answers
#      200 only while the backend reaches the database and Redis takes writes
#
# Idempotent: re-run any time to rebuild + roll the stack. The cert is only
# issued once (skipped when already present).
#
# Exit status: a failed readiness probe never stops the deploy. It is reported
# with what to check next, and the script exits 1 at the very end, after every
# step has run. Any other non-zero exit is a step that failed and stopped the
# script there.
#
#   ./scripts/deploy.sh
# =============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
ENV_FILE="${REPO_ROOT}/.env"

die() { echo "❌ $*" >&2; exit 1; }
log() { echo "[deploy] $*"; }

# One deploy, rollback or Postgres upgrade at a time: two would pull, build,
# tag and recreate the same containers at once. The lock goes when the script
# ends, however it ends.
exec 9>"${REPO_ROOT}/.deploy.lock"
command -v flock >/dev/null 2>&1 || die "flock not found — install util-linux."
flock -n 9 || die "another deploy, rollback or Postgres upgrade is running — let it finish first."

# ── preflight ────────────────────────────────────────────────────────────────
[ -f docker-compose.yml ] || die "no docker-compose.yml here — run from the repo root."
command -v docker >/dev/null 2>&1 || die "docker not found — run scripts/bootstrap-server.sh first."
docker info >/dev/null 2>&1 || die "can't talk to docker (add your user to the 'docker' group and re-login)."
[ -f "$ENV_FILE" ] || die ".env not found — restore the production .env from the password manager."

# Read a value from .env (keeps everything after the first '='). A missing key
# reads as empty: under pipefail, grep finding no line would fail the
# assignment, and set -e would end the script without a message.
envval() { grep -E "^$1=" "$ENV_FILE" | head -1 | cut -d= -f2- || true; }

# The checks below name a variable by its line number and name, never by its
# value: the output lands on the terminal and in a kept deploy log.
env_names() { cut -d= -f1 | sed 's/^/    /'; }

# 1a. no unfilled placeholders (the platform SMTP is a hard boot requirement).
# Match "=CHANGE_ME" (value assignments) only — the file's comments mention the
# token too, and matching those would refuse to launch forever.
if grep -qiE '=CHANGE_ME' "$ENV_FILE"; then
    echo "❌ .env still has CHANGE_ME placeholders — fill these first:" >&2
    grep -niE '=CHANGE_ME' "$ENV_FILE" | env_names >&2
    exit 1
fi

# 1a-bis. A lone unescaped "$" in a value is silently mangled by compose
# interpolation (an SMTP password "ab$cd" becomes "ab"); doubled "$$" is fine.
# Generated secrets never contain "$", so this only catches hand-entered creds.
if grep -qE '=([^$]*\$([^$]|$))' "$ENV_FILE"; then
    echo "⚠️  .env has value(s) with a lone '\$' — compose will truncate them." >&2
    echo "    If it's meant literally (common in SMTP tokens), double it to '\$\$':" >&2
    grep -nE '=([^$]*\$([^$]|$))' "$ENV_FILE" | env_names >&2
fi

# 1a-ter. .env holds every secret of the platform.
[ -n "$(find "$ENV_FILE" -maxdepth 0 \( -perm 600 -o -perm 400 \))" ] || \
    echo "⚠️  .env is readable by more than its owner — chmod 600 .env" >&2

# 1b. required vars present (compose fails to parse otherwise; the backend
#     refuses to boot without the email/secret ones)
REQUIRED="COMPOSE_PROJECT_NAME FRONTEND_DOMAIN DJANGO_ALLOWED_HOSTS \
DJANGO_SECRET_KEY FIELD_ENCRYPTION_KEY INVOICE_HASH_KEY \
POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD \
REDIS_PASSWORD BACKUP_ENCRYPTION_KEY EMAIL_HOST EMAIL_ADMIN \
GLITCHTIP_DOMAIN GLITCHTIP_DB_PASSWORD GLITCHTIP_SECRET_KEY"
missing=""
for v in $REQUIRED; do
    [ -n "$(envval "$v")" ] || missing="$missing $v"
done
[ -z "$missing" ] || die "missing/empty required .env vars:$missing"

# 1b-0. A secret typed by hand is the short one, and the backend's boot guards
# refuse only the known development values. A key that data or backups were
# sealed with is rotated, never overwritten, and a rotation has steps of its
# own: ALLOW_SHORT_SECRETS=1 in the environment deploys before it is done.
# (FIELD_ENCRYPTION_KEY has to be a Fernet key to boot at all.)
short=""
for v in DJANGO_SECRET_KEY INVOICE_HASH_KEY POSTGRES_PASSWORD APP_DB_PASSWORD \
         REDIS_PASSWORD BACKUP_ENCRYPTION_KEY GLITCHTIP_DB_PASSWORD \
         GLITCHTIP_SECRET_KEY; do
    value="$(envval "$v")"
    [ -z "$value" ] || [ "${#value}" -ge 32 ] || short="$short $v"
done
if [ -n "$short" ]; then
    if [ "${ALLOW_SHORT_SECRETS:-0}" = "1" ]; then
        echo "⚠️  .env secrets shorter than 32 characters, deploying anyway (ALLOW_SHORT_SECRETS=1) — rotate each the documented way:$short" >&2
    else
        die ".env secrets shorter than 32 characters:$short — rotate each the documented way (never overwrite a key that data or backups were sealed with), then deploy again. To deploy before the rotation: ALLOW_SHORT_SECRETS=1 ./scripts/deploy.sh (or update.sh)."
    fi
fi

# 1b-bis. backend and huey log in as the app's own database role (APP_DB_USER,
# no superuser) and fall back to the superuser while it is unset. Half a pair
# would log in with the wrong password.
APP_DB_USER_VALUE="$(envval APP_DB_USER)"
APP_DB_PASSWORD_VALUE="$(envval APP_DB_PASSWORD)"
if [ -n "$APP_DB_USER_VALUE" ] && [ -z "$APP_DB_PASSWORD_VALUE" ]; then
    die "APP_DB_USER is set but APP_DB_PASSWORD is empty — set both, or neither."
fi
if [ -z "$APP_DB_USER_VALUE" ] && [ -n "$APP_DB_PASSWORD_VALUE" ]; then
    die "APP_DB_PASSWORD is set but APP_DB_USER is empty — set both, or neither."
fi
if [ -n "$APP_DB_USER_VALUE" ] && [ "$APP_DB_USER_VALUE" = "$(envval POSTGRES_USER)" ]; then
    die "APP_DB_USER names the superuser POSTGRES_USER — the app's role has to be a role of its own."
fi
if [ -z "$APP_DB_USER_VALUE" ]; then
    log "WARN: the app logs in as the database superuser — give it its own role as the header of postgres/app_db_role.sh describes"
else
    # The app can't start until its role owns the database. Checked with this
    # checkout's script, which the running postgres container may not have
    # mounted yet, passed as an argument: a script read from stdin that never
    # arrived would pass as an empty one. A first deploy has no database to
    # check, and postgres creates the role along with it.
    pg_cid="$(docker compose ps -q postgres 2>/dev/null || true)"
    if [ -n "$pg_cid" ] && \
       [ "$(docker inspect -f '{{.State.Running}}' "$pg_cid" 2>/dev/null)" = "true" ]; then
        app_db_role_script="$(cat postgres/app_db_role.sh)"
        docker compose exec -T -e APP_DB_USER="$APP_DB_USER_VALUE" postgres \
            sh -c "$app_db_role_script" app_db_role.sh --check \
            || die "the database isn't handed to ${APP_DB_USER_VALUE} yet (above) — nothing deployed."
    fi
fi

# 1b-ter. the origin gate's secrets become nginx map keys, and the gateway
# refuses to start on one it can't use (nginx/render_config.sh) — checked here,
# before anything restarts.
for v in BUNNY_ORIGIN_SECRET BUNNY_ORIGIN_SECRET_NEXT; do
    value="$(envval "$v")"
    [ -z "$value" ] || [[ "$value" =~ ^[A-Za-z0-9]{32,64}$ ]] || \
        die "$v must be 32 to 64 letters and digits (openssl rand -hex 32)."
done
[ -n "$(envval BUNNY_ORIGIN_SECRET)" ] || [ -z "$(envval BUNNY_ORIGIN_SECRET_NEXT)" ] || \
    die "BUNNY_ORIGIN_SECRET_NEXT is set but BUNNY_ORIGIN_SECRET is empty."

PROJECT="$(envval COMPOSE_PROJECT_NAME)"
DOMAIN="$(envval FRONTEND_DOMAIN)"
EMAIL="$(envval EMAIL_ADMIN)"
ADMIN_HOST="$(envval SUPER_ADMIN_SUBDOMAIN)"; ADMIN_HOST="${ADMIN_HOST:-marillen}"
[ "$PROJECT" = "jasmin-platform" ] || \
    die "COMPOSE_PROJECT_NAME must be 'jasmin-platform': the data volumes carry that name, and another one would start on empty volumes. Got '$PROJECT'."

# 1c. certbots/linode.ini must exist BEFORE any `docker compose up` that starts
# the certbot service — compose bind-mounts it as a single file, and Docker
# materialises a missing bind source as a DIRECTORY, silently breaking cert
# renewals and blocking the later file creation. Checked unconditionally (not
# just on first issuance) for exactly that reason.
[ -f certbots/linode.ini ] || die "certbots/linode.ini missing. Create it empty with mode 600, then put your Linode API token in with an editor (a command holding the token would stay in the shell history):
   install -m 600 /dev/null certbots/linode.ini
   dns_linode_key = <token>
   dns_linode_version = 4
(needs your domain's nameservers pointed at Linode: the wildcard certificate is issued through Linode's DNS)."

log "domain=$DOMAIN project=$PROJECT"

# 1d. A new Postgres major can't open the old data directory. Started on its
# own new volume, it would serve an empty database the backend then migrates
# into, so the deploy stops until scripts/upgrade_postgres.sh has copied the
# data over.
./scripts/upgrade_postgres.sh --check || die "not deploying."

# 1e. Step 4 skips the snapshot and the migration trial while postgres isn't
# running, as on a first deploy, which has no data volume yet. With one, a
# stopped postgres holds data this deploy would migrate without either.
if [ -z "$(docker compose ps -q --status running postgres)" ] && \
   [ -n "$(docker volume ls -q --filter "name=${PROJECT}_postgres_data")" ]; then
    die "postgres isn't running, but its data volume exists — not deploying without a snapshot of it. Start it with: docker compose up -d --wait postgres (docker compose logs postgres says why it stopped), then deploy again."
fi

# 1f. backups/restore.sh marks the database it swaps in, and backend and huey
# refuse to start on it until the erasure replay has removed the mark
# (docker_entrypoint.sh): step 5 would wait for a backend that never turns
# healthy. A first deploy has no postgres to ask.
if [ -n "$(docker compose ps -q --status running postgres)" ]; then
    replay_pending="$(docker compose exec -T -e PGOPTIONS="-c search_path=pg_catalog" postgres sh -c \
        'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -At -v db="$POSTGRES_DB"' <<'SQL'
SELECT 1 FROM pg_database
WHERE datname = :'db'
  AND starts_with(shobj_description(oid, 'pg_database'), 'jasmin:erasure-replay-pending');
SQL
)" || die "can't read whether the database waits for the erasure replay — not deploying."
    [ -z "$replay_pending" ] || die "the database was restored from a backup and its erasure replay hasn't run — not deploying: backend and huey refuse to start on it until then. Run the replay (step 4 in the header of backups/restore.sh), then deploy again."
fi

# Container logs go to the systemd journal (docker-compose.yml); without the
# drop-in from bootstrap-server.sh journald keeps its own defaults, and one
# written by an older release names no rate limit.
grep -qs '^RateLimitBurst=' /etc/systemd/journald.conf.d/90-jasmin.conf || \
    log "WARN: the journald drop-in is missing or names no rate limit — run the '4a. journald' step of scripts/bootstrap-server.sh"

# ── 2. wildcard TLS cert (issue once) ────────────────────────────────────────
# Inspect-first: a bare `docker run -v name:/...` would AUTO-CREATE the named
# volume without compose's ownership labels, and newer compose versions then
# refuse to reuse it at `up`. No volume yet ⇒ definitely no cert.
CERT_VOL="${PROJECT}_certbot_conf"
# Probed with the certbot image compose pins, which reads this volume anyway,
# and without a network: the volume holds the private key.
CERT_PROBE_IMAGE="$(docker compose config --images | grep -E '^certbot/' | head -n 1 || true)"
[ -n "$CERT_PROBE_IMAGE" ] || die "can't read the certbot image from the compose file (docker compose config --images)."
have_cert=0
if docker volume inspect "$CERT_VOL" >/dev/null 2>&1; then
    if docker run --rm --network none -v "${CERT_VOL}:/etc/letsencrypt:ro" \
           --entrypoint test "$CERT_PROBE_IMAGE" \
           -f "/etc/letsencrypt/live/${DOMAIN}/fullchain.pem" 2>/dev/null; then
        have_cert=1
    fi
fi
if [ "$have_cert" -eq 1 ]; then
    log "TLS cert already present for ${DOMAIN} — skipping issuance"
else
    log "no cert yet — issuing wildcard cert for ${DOMAIN}"
    DOMAIN="$DOMAIN" EMAIL="$EMAIL" ./certbots/init-wildcard-cert.sh
fi

# ── 3. build ─────────────────────────────────────────────────────────────────
log "building images (first build takes a few minutes)"
# Stamped into the frontend bundle and /build.json: an app still running the
# previous build sees the new id and offers a reload. A timestamp stands in when
# there's no git checkout.
VITE_BUILD_ID="$(git rev-parse --short HEAD 2>/dev/null || date -u +%Y%m%d%H%M%S)"
export VITE_BUILD_ID
# The release these images are built as. Baked into the backend image too,
# where error reports (Sentry/GlitchTip) name it.
RELEASE="$(date -u +%Y%m%d-%H%M%S)-${VITE_BUILD_ID}"
export JASMIN_RELEASE="$RELEASE"
# The day, for the step in each Dockerfile that installs the distribution's
# newest packages: while the base image is unchanged, the build would otherwise
# reuse that step from an earlier deploy. Two deploys on one day share it.
SYSTEM_PACKAGES_DATE="${SYSTEM_PACKAGES_DATE:-$(date -u +%F)}"
export SYSTEM_PACKAGES_DATE

# Each release keeps its images under a release tag, <UTC time>-<build id>, so
# scripts/rollback.sh can switch back to one of the last KEEP_RELEASES without
# a rebuild. The time is in the tag because an image whose layers all come from
# the build cache keeps its old creation time.
KEEP_RELEASES=5
# The release tags of repository $1, newest first.
release_tags() {
    docker image ls "$1" --format '{{.Tag}}' | grep -E '^[0-9]{8}-[0-9]{6}-' | sort -r || true
}
# The images this repo builds, under the tag the services run (IMAGE_TAG).
JASMIN_IMAGES="$(docker compose config --images | grep '^jasmin/' | sort -u || true)"
[ -n "$JASMIN_IMAGES" ] || die "can't list the images compose builds (docker compose config --images) - nothing deployed."
# The release that ran before this one, named if the switch below fails: the
# release tag of the image the backend container runs. The newest tag can be a
# release rolled back from, or a build whose trial or migrations failed; it stands
# in only when there is no backend container. A stopped one counts (-a):
# ./scripts/upgrade_postgres.sh leaves it so. Read before the build adds this
# release's own tag.
backend_image="$(grep '^jasmin/backend:' <<< "$JASMIN_IMAGES" | sed -n 1p || true)"
PREVIOUS_RELEASE=""
if [ -n "$backend_image" ]; then
    backend_cid="$(docker compose ps -aq backend 2>/dev/null | sed -n 1p || true)"
    if [ -z "$backend_cid" ]; then
        PREVIOUS_RELEASE="$(release_tags "${backend_image%:*}" | sed -n 1p)"
    else
        running_id="$(docker inspect -f '{{.Image}}' "$backend_cid")"
        for tag in $(release_tags "${backend_image%:*}"); do
            if [ "$(docker image inspect -f '{{.Id}}' "${backend_image%:*}:${tag}" 2>/dev/null || true)" = "$running_id" ]; then
                PREVIOUS_RELEASE="$tag"
                break
            fi
        done
    fi
fi

# The build lands on the release tag only. The tag the services run moves in
# step 5, once the migration trial and the snapshot are through: until then a
# container started by hand still gets the release that is running, not a
# build whose migrations nothing has tried. The shell's IMAGE_TAG wins over
# the one in .env.
compose_release() { IMAGE_TAG="$RELEASE" docker compose "$@"; }
# --pull and the pull below fetch the newest build of each tag (python:3.14-slim,
# postgres:18-alpine, …), so OS and library fixes ship with every deploy instead
# of waiting for someone to pull by hand. A registry hiccup — a Docker Hub rate
# limit, an outage — must not block a hotfix, so both fall back to the images
# already on the host and say so.
if ! compose_release build --pull; then
    log "WARN: build with --pull failed — retrying with the base images already on this host"
    compose_release build || die "the build failed (above) — nothing deployed. If the package upgrade is what fails (a mirror is down), reuse the packages of the last deploy: SYSTEM_PACKAGES_DATE=<its day, YYYY-MM-DD> ./scripts/deploy.sh. That works only while the base images and the backend's Python packages (poetry.lock) are the same as then and its build cache is still there (step 7 removes it after 7 unused days); otherwise wait for the mirror"
fi
# The images that come from a registry as published (the others are built
# above). GlitchTip's is pinned to a patch release, so its own `up` fetches it
# once. Uptime Kuma's is pinned too, but fetched here, before anything switches.
docker compose pull --quiet postgres redis gateway certbot || \
    log "WARN: couldn't pull newer postgres/redis/nginx/certbot images — keeping the ones on this host"
docker compose pull --quiet uptime-kuma || \
    log "WARN: couldn't pull the uptime-kuma image — its start below tries again"

for image in $JASMIN_IMAGES; do
    repository="${image%:*}"
    # The release that ran last stays whatever its age: builds that never went
    # live count among the newest, and rollback.sh switches back to it.
    # Removing a tag deletes the image only when no other tag or container
    # still uses it.
    release_tags "$repository" | tail -n +$((KEEP_RELEASES + 1)) \
        | while read -r tag; do
            if [ "$tag" = "$PREVIOUS_RELEASE" ]; then
                continue
            fi
            docker rmi "${repository}:${tag}" >/dev/null 2>&1 || true
        done
done
log "release ${RELEASE} built (the last ${KEEP_RELEASES} are kept)"

# ── 4. try the migrations on a copy, snapshot the database, migrate it ──────
# Skipped when postgres isn't running yet (a first deploy has no data to lose).
PG_CID="$(docker compose ps -q postgres 2>/dev/null || true)"
if [ -n "$PG_CID" ] && \
   [ "$(docker inspect -f '{{.State.Running}}' "$PG_CID" 2>/dev/null)" = "true" ]; then
    # backups/restore.sh holds this lock while it runs, inside the backup
    # container this deploy would recreate, with backend and huey stopped on
    # purpose. Busybox's flock can't tell a held lock from one it couldn't
    # check, so both stop the deploy.
    compose_release run --rm --no-deps -T --entrypoint flock backup \
        -n /backups/.restore.lock true >/dev/null 2>&1 \
        || die "a database restore is running (or its lock /backups/.restore.lock couldn't be checked) — not deploying. Let backups/restore.sh finish first."
    # CI migrates empty schemas only; this runs the new release's migrations on
    # a copy of the live data first.
    log "trying the new migrations on a copy of the database"
    trial_status=0
    ./scripts/migration_trial.sh "jasmin/backend:${RELEASE}" "$PG_CID" || trial_status=$?
    trial_remedy="Fix the migration forward and push."
    if [ "$trial_status" -eq 3 ]; then
        trial_remedy="No migration ran: the disk is too full for the copy (above). Free some space, then deploy again."
    fi
    [ "$trial_status" -eq 0 ] \
        || die "migration trial FAILED — not deploying. Nothing changed: the running containers are untouched (right after ./scripts/upgrade_postgres.sh, backend, huey and backup stay stopped, as it left them) and the services still start the release that ran before. ${trial_remedy}"
    # The migrations run right after this, so it is the last moment the database
    # matches the running release, which goes on serving. The freshly built
    # backup image takes the snapshot like its nightly dumps — encrypted,
    # verified, copied off-host — as
    # backups/<db>_predeploy_<timestamp>.sql.gz.gpg, which the backup prune
    # keeps like any other backup. FAIL-CLOSED: no snapshot, no deploy.
    log "snapshotting the database before migrations run"
    compose_release run --rm --no-deps -T backup predeploy \
        || die "pre-deploy snapshot FAILED — not deploying. Nothing changed; the backup output above says why."
    # On the live database, while the running release goes on serving: a
    # migration leaves the release before it able to run (CLAUDE.md,
    # "Migrations"). The command the trial ran, past the entrypoint, whose
    # collectstatic would replace the running release's static files. The
    # backend's own migrate in step 5 then finds nothing left to do.
    log "running the new migrations (the running release goes on serving)"
    compose_release run --rm --no-deps -T --entrypoint python backend \
        manage.py migrate_schemas --noinput \
        || die "the migrations FAILED on the live database (above) — stopped before the switch. The containers and the release they run are unchanged (right after ./scripts/upgrade_postgres.sh, backend, huey and backup stay stopped, as it left them). Migrations that finished stay applied; the one that failed was rolled back. A statement timeout or a deadlock means live work held a table: deploy again at a quieter moment. Anything else: fix the migration forward and push."
    # backups/restore.sh keeps the database a restore replaced
    # (<db>_pre_restore_<UTC time>), a copy no one confirmed (<db>_restore) and
    # the copy a swap back set aside (<db>_restored_<UTC time>) until someone
    # drops them: full copies with personal data no erasure reaches. The time
    # in a name says when the restore made it.
    if ! restore_copies="$(docker compose exec -T -e PGOPTIONS="-c search_path=pg_catalog" postgres sh -c \
        'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -At -F "  "' 2>/dev/null <<'SQL'
SELECT datname, pg_size_pretty(pg_database_size(oid))
FROM pg_database
WHERE datname ~ '_(restore|restored_[0-9_]+|pre_restore_[0-9_]+)$'
ORDER BY datname;
SQL
)"; then
        log "WARN: could not list the databases a restore may have left (docker compose exec -e PGOPTIONS='-c search_path=pg_catalog' postgres psql -U <POSTGRES_USER> -l shows them)"
    elif [ -n "$restore_copies" ]; then
        log "WARN: databases a restore left, with personal data no erasure reaches — drop each once it is no longer needed (docker compose exec postgres dropdb -U <POSTGRES_USER> <name>):"
        echo "$restore_copies" | sed 's/^/    /'
    fi
else
    log "postgres not running — no pre-deploy snapshot (first deploy?)"
fi

# Database dumps belong in backups/ only encrypted.
plain_dumps="$(find backups -maxdepth 1 -type f \( -name '*.sql' -o -name '*.sql.gz' \) 2>/dev/null || true)"
if [ -n "$plain_dumps" ]; then
    log "WARN: unencrypted database dumps in backups/ — delete them once you've confirmed the encrypted backups:"
    echo "$plain_dumps" | sed 's/^/    /'
fi

# ── 5. bring up the core stack and Uptime Kuma ──────────────────────────────
# From here on the tag the services run and then the containers switch to this
# build: a step that fails leaves the stack half switched, and the readiness
# probe with its advice below never runs.
stopped_while_switching() {
    echo "❌ The deploy stopped while starting release ${RELEASE}; the step above says why." >&2
    if [ -n "$PREVIOUS_RELEASE" ]; then
        echo "   To go back to the release that ran before: ./scripts/rollback.sh ${PREVIOUS_RELEASE}" >&2
    else
        echo "   ./scripts/rollback.sh lists the releases to go back to." >&2
    fi
}
trap stopped_while_switching ERR

# The Bunny edges whose X-Forwarded-For the origin gate trusts (only while
# BUNNY_ORIGIN_SECRET is set). A failed fetch keeps the list already there.
log "refreshing the Bunny edge list"
./scripts/refresh_bunny_edge_ips.sh --no-reload \
    || log "WARN: Bunny edge list not refreshed (above) — the gateway keeps the one it has"

for image in $JASMIN_IMAGES; do
    docker tag "${image%:*}:${RELEASE}" "$image"
done
log "starting core services"
docker compose up -d postgres redis backend huey frontend gateway certbot backup

# GlitchTip needs its own role and database, created once by hand (see the
# glitchtip comment in docker-compose.yml); without it glitchtip-migrate can
# only fail. A failed GlitchTip start, there or later, mustn't end the deploy:
# up exits non-zero when glitchtip-migrate fails, and the gateway restart and
# the health checks below still have to run.
glitchtip_db="$(docker compose exec -T -e PGOPTIONS="-c search_path=pg_catalog" postgres sh -c \
    'psql -X -U "$POSTGRES_USER" -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname = '"'"'glitchtip'"'"'"' \
    2>/dev/null || true)"
if [ "$glitchtip_db" = "1" ]; then
    log "starting glitchtip"
    docker compose up -d glitchtip-web \
        || log "WARN: glitchtip didn't start — see docker compose logs glitchtip-migrate"
else
    log "no glitchtip database yet — glitchtip stays stopped (see docker-compose.yml)"
fi

# nginx renders its template and reads the mounted files only at its start, and
# `up -d` leaves the gateway running while its own definition is unchanged: the
# restart brings this release's config in. Sub-second.
log "restarting gateway (it reads this release's config at its start)"
docker compose restart gateway

# On its own, after the gateway: a monitor that doesn't start mustn't end the
# deploy.
log "starting uptime-kuma"
docker compose up -d uptime-kuma \
    || log "WARN: uptime-kuma didn't start — see docker compose logs uptime-kuma"

# ── 6. wait for the backend to go healthy ────────────────────────────────────
log "waiting for the backend (a first deploy migrates here, which can take minutes)"
BACKEND_CID="$(docker compose ps -q backend)"
healthy=0
for _ in $(seq 1 60); do
    status="$(docker inspect --format '{{.State.Health.Status}}' "$BACKEND_CID" 2>/dev/null || echo starting)"
    if [ "$status" = "healthy" ]; then healthy=1; break; fi
    sleep 10
done
if [ "$healthy" -ne 1 ]; then
    log "WARN: backend not healthy yet. Tail logs with: docker compose logs -f backend"
fi

# ── 7. reclaim disk space ────────────────────────────────────────────────────
# The --pull and the pull above leave each image they replace behind, untagged,
# and every build adds to the build cache; nothing else removes either from the
# disk Postgres, Redis and the backups share. Pruned here, once the containers
# run the new images and no longer hold the old ones: untagged images, and build
# cache unused for 7 days. `image prune -a` or `system prune -a` would also
# delete the release-tagged images scripts/rollback.sh switches back to. A
# failed prune never fails the deploy.
log "pruning untagged images and build cache unused for 7 days"
docker image prune -f \
    || log "WARN: docker image prune failed — untagged images stay on disk (docker system df)"
docker builder prune -f --filter until=168h \
    || log "WARN: docker builder prune failed — old build cache stays on disk (docker system df)"

# ── 8. readiness smoke test ──────────────────────────────────────────────────
# /health/ready/ answers 200 only while the backend reaches the database and
# Redis takes writes. /health/, the containers' healthcheck, stays 200 through
# an outage of either, so "healthy" above doesn't mean "serving". A failure
# stops nothing: it is reported here, and the script exits 1 at the very end.

# Prints the HTTP code of URL $1. No answer yet (000, the gateway restarted a
# moment ago) and 5xx are retried a few times; --max-time keeps a hung backend
# from stalling the deploy. curl prints 000 itself when it gets no answer.
# The certificate is verified: an expired one, or one for another name, counts
# as no answer.
probe() {
    local attempt code
    for attempt in 1 2 3 4 5 6; do
        code="$(curl -sS -o /dev/null --max-time 10 -w '%{http_code}' "$1" 2>/dev/null || true)"
        code="${code:-000}"
        case "$code" in
            000 | 5??) ;;
            *) break ;;
        esac
        [ "$attempt" -eq 6 ] || sleep 5
    done
    echo "$code"
}

# What a failed readiness probe means and where to look next. $1: the URL,
# $2: the HTTP code it answered.
warn_not_ready() {
    local meaning
    case "$2" in
        503) meaning="The backend answers but can't reach the database or can't write to Redis." ;;
        502 | 504) meaning="The gateway can't reach the backend." ;;
        000) meaning="No answer: the gateway is down, its certificate is expired or doesn't match, DNS fails, or the backend hangs." ;;
        *) meaning="The readiness probe never answers that: is this the right host and release?" ;;
    esac
    cat >&2 <<EOF

⚠️  ==========================================================================
⚠️  NOT READY: $1 -> HTTP $2
⚠️  ${meaning}
⚠️  The containers may still report healthy: their healthcheck, /health/, touches
⚠️  neither the database nor Redis. Real requests are failing.
⚠️  Next:
⚠️    docker compose ps                     # postgres, redis, backend up and healthy?
⚠️    docker compose logs --tail=200 backend
⚠️        # "health.ready.unavailable component=..." names what failed, the
⚠️        # traceback below it says why
⚠️    docker compose logs --tail=100 postgres redis gateway
⚠️    docker compose exec redis sh -c 'REDISCLI_AUTH="\$REDIS_PASSWORD" redis-cli info memory'
⚠️        # used_memory over maxmemory: Redis refuses writes
⚠️  Check again with: curl -sS $1
⚠️      # a certificate problem is named in curl's error
⚠️  If this release is the cause: ./scripts/rollback.sh
⚠️  ==========================================================================
EOF
}

READY_URL="https://${DOMAIN}/health/ready/"
ready_code="$(probe "$READY_URL")"
log "${READY_URL} -> HTTP ${ready_code} (expect 200)"
if [ "$ready_code" != "200" ]; then
    warn_not_ready "$READY_URL" "$ready_code"
fi

echo ""
echo "✅ Deploy run complete."
echo "   Next (CLAUDE.md, \"Production deployment\", describes the stack):"
echo "   1. Add your IP to nginx/super_admin_allowlist/super_admin_allowed_ips.conf, then:"
echo "        docker compose exec gateway nginx -s reload"
echo "      IPv4 only: IPv6 visitors arrive under Docker's bridge address (172.x.0.1)."
echo "      Never allow that one, and publish no AAAA record for a host on this server."
echo "   2. Log in at https://${ADMIN_HOST}.${DOMAIN} and create your tenants."
echo "      While BUNNY_ORIGIN_SECRET is set, add each new tenant host to the Bunny"
echo "      pull zone first: the gateway gives a host that bypasses Bunny no answer."
echo "   3. Configure EACH tenant's own SMTP before inviting its users."
echo "   4. Wire off-host backups (RCLONE_REMOTE in .env), then run scripts/restore_drill.sh."
echo "   5. Uptime Kuma: ssh -L 3001:localhost:3001 <host>, open http://localhost:3001"
echo "      and add the monitors (the HTTPS ones with certificate-expiry notification);"
echo "      set KUMA_PUSH_BACKUP_URL / KUMA_PUSH_HUEY_URL / KUMA_PUSH_SMTP_URL in .env."
if [ -n "$(envval DJANGO_SUPERUSER_PASSWORD)" ]; then
    echo "   6. DJANGO_SUPERUSER_PASSWORD is still set in .env. It is read only while no"
    echo "      super-admin exists: sign in, change that password, then empty the line."
    echo "      The next deploy takes it out of the backend and huey containers."
fi

# The readiness verdict, after every step has run.
if [ "$ready_code" != "200" ]; then
    echo "" >&2
    echo "❌ The stack is up but NOT READY: ${READY_URL} answered HTTP ${ready_code} (see the warning above)." >&2
    exit 1
fi
