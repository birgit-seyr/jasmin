#!/usr/bin/env bash
# Restore drill — restores a backup into a throwaway sandbox postgres with
# backups/restore.sh itself and writes a per-table row-count comparison vs
# the live prod DB, dry-runs the GDPR erasure replay against the restored
# data, checks that the app's keys open it, restores the backup once more
# over a migrated copy of it, then unpacks the chosen media archive the way a
# real restore does, as the app's own user, to prove that half restores too.
#
# Usage:
#     ./scripts/restore_drill.sh                       # newest file in ./backups/
#     ./scripts/restore_drill.sh ./backups/foo.sql
#     ./scripts/restore_drill.sh ./backups/foo.sql.gz.gpg
#
#     MEDIA_ARCHIVE=./backups/bar_media_20260525_020000.tar.gz.gpg \
#         ./scripts/restore_drill.sh                   # pin the media archive
#
#     DRILL_PICK=random ./scripts/restore_drill.sh     # a random older dump
#                                                      # and media archive
#
# Artifact choice:
#     By default the drill opens the newest dump and the newest media archive.
#     DRILL_PICK=random instead picks, independently for each, a random one of
#     the artifacts OLDER than the newest — those are otherwise never opened
#     until they are needed. With only one artifact present it falls back to
#     that one. An explicit backup path or MEDIA_ARCHIVE always wins. Expect
#     the row-count comparison to show more drift against live for an older
#     dump.
#
# Off-host copies:
#     The drill reads files on this server. To prove that a copy on the
#     external storage restores, fetch one first, and remove it afterwards:
#
#         docker compose exec backup sh -c 'rclone lsf "$RCLONE_REMOTE" --files-only'
#         docker compose exec backup sh -c \
#             'rclone copyto "$RCLONE_REMOTE/$1" "/backups/off-host/$1"' sh <file>
#         ./scripts/restore_drill.sh ./backups/off-host/<file>
#         docker compose exec backup rm -r /backups/off-host
#
#     Fetch a media archive the same way and name it in MEDIA_ARCHIVE.
#
# Keys:
#     A dump restores whatever the app's keys are. So the drill also decrypts
#     every encrypted value of the restored data with FIELD_ENCRYPTION_KEY
#     and verifies the hash of every finalized invoice with INVOICE_HASH_KEY.
#     By default it takes both from the huey container, which says nothing
#     about the copies kept off the server. To check those, paste them from
#     the password manager; the erasure replay then runs with them too:
#
#         ( read -rsp 'BACKUP_ENCRYPTION_KEY: ' BACKUP_ENCRYPTION_KEY; echo
#           read -rsp 'FIELD_ENCRYPTION_KEY: ' OFFSERVER_FIELD_ENCRYPTION_KEY; echo
#           read -rsp 'INVOICE_HASH_KEY: ' OFFSERVER_INVOICE_HASH_KEY; echo
#           export BACKUP_ENCRYPTION_KEY OFFSERVER_FIELD_ENCRYPTION_KEY OFFSERVER_INVOICE_HASH_KEY
#           ./scripts/restore_drill.sh )
#
#     The parentheses end the variables with the drill. The two have names of
#     their own because compose prefers the shell to .env: under the app's
#     names, a key left exported would reach the live containers with the next
#     deploy. Either can be given alone. OFFSERVER_INVOICE_HASH_KEY_FALLBACKS
#     goes with the invoice key once that key has been rotated, whatever the
#     backup's age: an invoice keeps the hash it was sealed with. For the field
#     key, a backup from before a rotation needs <current>,<retired>.
#
# Restores:
#     Both restores run backups/restore.sh from this checkout in the backup
#     image, the way a real restore runs: into a new database, which a
#     throwaway app role fills (postgres/app_db_role.sh), then the swap
#     (confirmed up front), against the sandbox only. Its /backups is a
#     scratch directory holding just the dump, so its ledger refresh writes
#     nowhere near the real ledger. A plain .sql is first wrapped the way
#     backup.sh writes dumps, under a throwaway passphrase, since restore.sh
#     reads only those.
#
#     The first restore goes onto a server without the database, so
#     restore.sh only renames its copy. The second meets what a real one
#     meets: a live database that has grown since the dump, which the swap
#     replaces. The sandbox database plays that part: the restored backup,
#     migrated by the replay dry run or the key check when one ran, plus in
#     every schema a table with a foreign key into a table of the dump, and a
#     schema the dump doesn't know with a foreign key into public. These are
#     what a dump's DROP statements fail on when it is replayed over a
#     database.
#     The restore has to bring back the dump's tables and nothing else, and
#     keep the replaced database, added objects included.
#
# Requires:
#     - docker
#     - the prod stack running (we read POSTGRES_USER/DB from its env and
#       query the live DB for the comparison column, and run restore.sh in
#       the backup container's image; BACKUP_IMAGE=<image> names another)
#     - for .sql.gz.gpg files: BACKUP_ENCRYPTION_KEY in the environment
#       (sourced from .env on prod, kept in your password manager)
#     - room in docker's storage for the decrypted dump, which restore.sh
#       stages in its container's own filesystem, and under $TMPDIR for the
#       drill's encrypted copy of a plain .sql dump (point TMPDIR elsewhere if
#       /tmp is small)
#     - for the erasure replay, the keys and the media archive: the huey
#       container, running or stopped (its image reads the data and unpacks
#       the archive), and room in docker's storage for one unpacked copy of
#       the media tree (the media tree is PDFs and images, not rows)
#
# Output:
#     backups/restore-drills/YYYY-MM-DD_HHMMSS.md  (markdown; gitignored, next to
#     the backups it checks). Record each run on the "Restore-from-backup
#     drill" item of the super-admin ops checklist — its run log is the
#     record of every drill.
#
# Exit status:
#     Non-zero if either restore failed, if the media archive was found but
#     failed to restore, if the erasure replay could not run against the
#     restored data, or if a key does not open all of it or its check did not
#     run to its end. A key reported as SKIPPED or NOT PROVEN is no failure,
#     so read the Summary. Neither is a missing media archive — a deployment
#     with no uploads yet legitimately has none.
#
# Safety:
#     The sandbox container has no network (the containers that use it join
#     it and connect to localhost) and is torn down at the end, with every
#     database the restores made in it. Prod is read-only for the row-count
#     query — no writes anywhere near it. Every superuser session the drill
#     opens looks names up in pg_catalog only and reads plain tables only, under
#     quoted names: the app owns its database and may have put operators,
#     functions or views there, which must not run with a superuser's
#     rights. The dump is staged in a throwaway mktemp dir and the media
#     archive unpacked into a throwaway docker volume, both removed by the
#     exit trap, and NEVER in ./backups or media_volume, which hold the real
#     backups and the live uploads. The drill writes only its log, under
#     backups/restore-drills/; no backup artifact is moved or deleted.

set -euo pipefail

# ── Configuration ──────────────────────────────────────────────────────────
SANDBOX_CONTAINER="jasmin-restore-sandbox"
SANDBOX_DB="jasmin_sandbox"
SANDBOX_USER="jasmin_sandbox"
# Throwaway: the container has no network, so only what joins it can connect.
SANDBOX_PASSWORD="sandbox_$(date +%s)_$RANDOM"
# The app's role in the sandbox: restore.sh fills its copies as it, as a real
# restore does, and the erasure replay logs in as it, as huey does.
SANDBOX_APP_USER="jasmin_sandbox_app"
SANDBOX_APP_PASSWORD="sandbox_app_$(date +%s)_$RANDOM"
# Every superuser session looks names up in pg_catalog only (see "Safety").
CATALOG_ONLY="-c search_path=pg_catalog"
PROD_POSTGRES_CONTAINER="${PROD_POSTGRES_CONTAINER:-$(docker compose ps -q postgres 2>/dev/null || true)}"
OUTPUT_DIR="backups/restore-drills"
# One file per run: a rerun on the same day keeps the earlier log.
OUTPUT_FILE="${OUTPUT_DIR}/$(date +%Y-%m-%d_%H%M%S).md"
# Media-verification state. Declared up front because the exit trap reads
# MEDIA_SCRATCH_VOLUME under ``set -u``, and it must be empty until the volume
# is created.
MEDIA_SCRATCH_VOLUME=""
MEDIA_STATUS="not run"
MEDIA_FAILED=0
# Erasure-replay state; APP_ENV_FILE holds the app's secrets while it exists,
# so the exit trap removes it too.
APP_ENV_FILE=""
REPLAY_STATUS="not run"
REPLAY_FAILED=0
# Key-check state.
FIELD_KEY_STATUS="not run"
INVOICE_KEY_STATUS="not run"
KEYS_FAILED=0
# Restore state. SCRATCH_DIR is restore.sh's /backups and holds the dump; the
# decrypted copy goes into the restore container's own filesystem. Declared up
# front for the exit trap.
RESTORE_SH="$(pwd)/backups/restore.sh"
APP_DB_ROLE_SH="$(pwd)/postgres/app_db_role.sh"
SCRATCH_DIR=""
RESTORE_STATUS="not run"
MIGRATED_STATUS="not run"
MIGRATED_FAILED=0
TABLE_COUNT_SQL="SELECT count(*) FROM pg_tables
                 WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
# The tables the restore over a migrated copy adds, and has to see gone.
DRILL_OBJECTS_SQL="SELECT count(*) FROM pg_class c
                   JOIN pg_namespace n ON n.oid = c.relnamespace
                   WHERE c.relkind = 'r'
                     AND (c.relname = 'restore_drill_extra' OR n.nspname = 'restore_drill_tenant')"
# "newest" (default) or "random" — see "Artifact choice" in the header.
DRILL_PICK="${DRILL_PICK:-newest}"
case "$DRILL_PICK" in
    newest | random) ;;
    *)
        echo "ERROR: DRILL_PICK must be 'newest' or 'random', got '$DRILL_PICK'." >&2
        exit 1
        ;;
esac

# Print one artifact path from the paths on stdin, which arrive newest first
# (``ls -t``): the newest, or with DRILL_PICK=random a random older one.
pick_artifact() {
    local paths=()
    local path
    while IFS= read -r path; do
        [ -n "$path" ] && paths+=("$path")
    done
    [ "${#paths[@]}" -gt 0 ] || return 0
    if [ "$DRILL_PICK" = "random" ] && [ "${#paths[@]}" -gt 1 ]; then
        printf '%s\n' "${paths[1 + RANDOM % (${#paths[@]} - 1)]}"
    else
        printf '%s\n' "${paths[0]}"
    fi
}

# ── Argument: backup file ──────────────────────────────────────────────────
BACKUP="${1:-}"
if [ -z "$BACKUP" ]; then
    # Pick from the backups under ./backups/. ``ls -t`` sorts by mtime
    # descending; redirect stderr because either glob may not match.
    BACKUP="$(ls -t backups/*.sql.gz.gpg backups/*.sql 2>/dev/null | pick_artifact || true)"
fi

if [ -z "$BACKUP" ] || [ ! -f "$BACKUP" ]; then
    echo "ERROR: no backup file found." >&2
    echo "Pass one explicitly: $0 <path-to-backup>" >&2
    echo "Or put one under ./backups/ and re-run." >&2
    exit 1
fi

if [ -z "$PROD_POSTGRES_CONTAINER" ]; then
    echo "ERROR: prod postgres container not found. Is the stack up?" >&2
    echo "(Looked for: docker compose ps -q postgres)" >&2
    exit 1
fi

if [ ! -f "$RESTORE_SH" ] || [ ! -f "$APP_DB_ROLE_SH" ]; then
    echo "ERROR: $RESTORE_SH or $APP_DB_ROLE_SH not found. Run the drill from the repo root." >&2
    exit 1
fi

# restore.sh needs psql, gpg and backup.sh, which the backup image has.
BACKUP_IMAGE="${BACKUP_IMAGE:-}"
if [ -z "$BACKUP_IMAGE" ]; then
    BACKUP_CONTAINER="$(docker compose ps -q backup 2>/dev/null || true)"
    if [ -n "$BACKUP_CONTAINER" ]; then
        BACKUP_IMAGE="$(docker inspect -f '{{.Config.Image}}' "$BACKUP_CONTAINER")"
    fi
fi
if [ -z "$BACKUP_IMAGE" ]; then
    echo "ERROR: backup container not found, so there is no image to run restore.sh in." >&2
    echo "Start it (docker compose up -d backup) or name an image: BACKUP_IMAGE=<image> $0" >&2
    exit 1
fi

# ── Prep output dir + header ───────────────────────────────────────────────
mkdir -p "$OUTPUT_DIR"
BACKUP_MTIME=$(date -r "$BACKUP" '+%Y-%m-%d %H:%M:%S')

{
    echo "# Restore drill — $(date '+%Y-%m-%d %H:%M:%S')"
    echo ""
    echo "- **Backup file:** \`$BACKUP\`"
    echo "- **Artifact choice:** ${DRILL_PICK}"
    echo "- **Backup mtime:** $BACKUP_MTIME"
    echo "- **Operator:** $(whoami)"
    echo "- **Host:** $(hostname)"
    echo ""
} > "$OUTPUT_FILE"

echo "Restore drill starting — log: $OUTPUT_FILE"

# ── Cleanup hook (always runs, even on failure) ────────────────────────────
cleanup() {
    # Extend this function rather than adding a second ``trap ... EXIT``: a
    # second trap on the same signal REPLACES this one, silently leaving the
    # sandbox container running.
    if [ -n "$MEDIA_SCRATCH_VOLUME" ]; then
        echo "Removing media scratch volume ($MEDIA_SCRATCH_VOLUME)..."
        # A run ended by a signal can leave the unpacking containers behind,
        # and docker removes no volume a container still mounts.
        docker ps -aq --filter "label=jasmin-restore-drill=$$" \
            | xargs -r docker rm -f > /dev/null 2>&1 || true
        if ! docker volume rm "$MEDIA_SCRATCH_VOLUME" > /dev/null 2>&1; then
            echo "WARNING: could not remove the docker volume $MEDIA_SCRATCH_VOLUME." >&2
            echo "  It holds a decrypted copy of the media archive. Remove it with:" >&2
            echo "    docker volume rm $MEDIA_SCRATCH_VOLUME" >&2
        fi
    fi
    if [ -n "$APP_ENV_FILE" ]; then
        rm -f "$APP_ENV_FILE"
    fi
    if [ -n "$SCRATCH_DIR" ] && [ -d "$SCRATCH_DIR" ]; then
        rm -rf "$SCRATCH_DIR"
    fi
    if docker ps -q --filter "name=^${SANDBOX_CONTAINER}$" | grep -q .; then
        echo "Tearing down sandbox container..."
        docker stop "$SANDBOX_CONTAINER" > /dev/null 2>&1 || true
        docker rm "$SANDBOX_CONTAINER" > /dev/null 2>&1 || true
    fi
}
trap cleanup EXIT

# ── Spin up sandbox postgres ───────────────────────────────────────────────
echo "Starting sandbox postgres ($SANDBOX_CONTAINER)..."
docker run -d --rm --network none \
    --name "$SANDBOX_CONTAINER" \
    -e POSTGRES_DB="$SANDBOX_DB" \
    -e POSTGRES_USER="$SANDBOX_USER" \
    -e POSTGRES_PASSWORD="$SANDBOX_PASSWORD" \
    postgres:18-alpine > /dev/null

# Wait for accept-connections. ``pg_isready`` returns 0 once it's ready.
# Over TCP: on its first start the image runs a temporary server on the
# socket only, which answers on it too, and stops it again.
for _ in $(seq 1 30); do
    if docker exec "$SANDBOX_CONTAINER" pg_isready -h 127.0.0.1 -U "$SANDBOX_USER" -d "$SANDBOX_DB" > /dev/null 2>&1; then
        break
    fi
    sleep 1
done

if ! docker exec "$SANDBOX_CONTAINER" pg_isready -h 127.0.0.1 -U "$SANDBOX_USER" -d "$SANDBOX_DB" > /dev/null 2>&1; then
    echo "ERROR: sandbox postgres didn't become ready in 30s" >&2
    exit 1
fi

# ── Restore ────────────────────────────────────────────────────────────────
# Through backups/restore.sh (see "Restores" in the header).
SCRATCH_DIR="$(mktemp -d)"
case "$BACKUP" in
    *.sql.gz.gpg)
        if [ -z "${BACKUP_ENCRYPTION_KEY:-}" ]; then
            echo "ERROR: BACKUP_ENCRYPTION_KEY not set — cannot decrypt $BACKUP" >&2
            echo "Source .env on the prod host, or type it at a prompt, where the shell history doesn't keep it:" >&2
            echo "    read -rs BACKUP_ENCRYPTION_KEY && export BACKUP_ENCRYPTION_KEY" >&2
            exit 1
        fi
        DUMP_NAME="$(basename "$BACKUP")"
        DUMP_SOURCE="$(cd "$(dirname "$BACKUP")" && pwd)/${DUMP_NAME}"
        RESTORE_KEY="$BACKUP_ENCRYPTION_KEY"
        ;;
    *.sql)
        DUMP_NAME="drill_dump.sql.gz.gpg"
        DUMP_SOURCE="${SCRATCH_DIR}/${DUMP_NAME}"
        RESTORE_KEY="drill_$(date +%s)_$RANDOM"
        RESTORE_KEY="$RESTORE_KEY" docker run --rm -i \
            -v "${SCRATCH_DIR}:/backups" \
            -e RESTORE_KEY \
            --entrypoint sh "$BACKUP_IMAGE" \
            -c 'gzip | { printf "%s\n" "$RESTORE_KEY" | gpg --batch --yes --quiet --symmetric --cipher-algo AES256 --passphrase-fd 3 --output "/backups/$1" 3<&0 0<&4 4<&-; } 4<&0' \
            sh "$DUMP_NAME" < "$BACKUP"
        ;;
    *)
        echo "ERROR: unsupported backup format: $BACKUP" >&2
        echo "Supported: .sql, .sql.gz.gpg" >&2
        exit 1
        ;;
esac

# Runs restore.sh against the sandbox, the swap confirmed, and prints its
# output. The encryption key reaches docker through its environment, not
# its arguments. Its free-space check would measure the host scratch
# directory mounted as /backups, not the sandbox's disk, so it only warns.
run_restore() {
    BACKUP_ENCRYPTION_KEY="$RESTORE_KEY" docker run --rm \
        --network "container:${SANDBOX_CONTAINER}" \
        -v "${SCRATCH_DIR}:/backups" \
        -v "${DUMP_SOURCE}:/backups/${DUMP_NAME}:ro" \
        -v "${RESTORE_SH}:/drill/restore.sh:ro" \
        -v "${APP_DB_ROLE_SH}:/usr/local/bin/app_db_role.sh:ro" \
        -e POSTGRES_HOST=127.0.0.1 \
        -e POSTGRES_PORT=5432 \
        -e POSTGRES_DB="$SANDBOX_DB" \
        -e POSTGRES_USER="$SANDBOX_USER" \
        -e POSTGRES_PASSWORD="$SANDBOX_PASSWORD" \
        -e APP_DB_USER="$SANDBOX_APP_USER" \
        -e APP_DB_PASSWORD="$SANDBOX_APP_PASSWORD" \
        -e BACKUP_ENCRYPTION_KEY \
        -e ALLOW_MISSING_GDPR_LEDGER=1 \
        -e ALLOW_LOW_DISK=1 \
        -e CONFIRM_SWAP=1 \
        --entrypoint sh "$BACKUP_IMAGE" \
        /drill/restore.sh "/backups/${DUMP_NAME}" 2>&1
}

# Prints the result of the query $2 on the sandbox database $1.
sandbox_query() {
    docker exec -e PGOPTIONS="$CATALOG_ONLY" "$SANDBOX_CONTAINER" \
        psql -X -At -v ON_ERROR_STOP=1 -U "$SANDBOX_USER" -d "$1" -c "$2"
}

# Prints "<schema> <TAB> <table> <TAB> <rows>" for every plain table of the
# database $3 in the container $1, read as $2; <rows> is empty for a table
# that went or changed. The app names the tables: format() quotes them, the
# printed names have their control characters (a tab, a newline) turned into
# "?" so they keep to their field, and every count is a statement of its own
# (\gexec) that locks its table first and counts it only while it is a plain
# table, as a view put under its name would run the app's code.
table_rows() {
    docker exec -i -e PGOPTIONS="$CATALOG_ONLY" "$1" \
        psql -X -q -At -F "$(printf '\t')" -v ON_ERROR_STOP=1 -U "$2" -d "$3" <<'SQL'
CREATE FUNCTION pg_temp.table_rows(schema_name name, table_name name) RETURNS bigint
LANGUAGE plpgsql AS $$
DECLARE
    total bigint;
BEGIN
    EXECUTE format('LOCK TABLE %I.%I IN ACCESS SHARE MODE', schema_name, table_name);
    IF NOT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = schema_name AND c.relname = table_name
          AND c.relkind IN ('r', 'p')
    ) THEN
        RETURN NULL;
    END IF;
    EXECUTE format('SELECT count(*) FROM %I.%I', schema_name, table_name) INTO total;
    RETURN total;
EXCEPTION WHEN undefined_table OR invalid_schema_name THEN
    RETURN NULL;
END
$$;
SELECT format('SELECT %L, %L, pg_temp.table_rows(%L, %L)',
              regexp_replace(n.nspname, '[[:cntrl:]]', '?', 'g'),
              regexp_replace(c.relname, '[[:cntrl:]]', '?', 'g'),
              n.nspname, c.relname)
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p')
  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname !~ '^pg_'
ORDER BY n.nspname, c.relname
\gexec
SQL
}

# The last lines of a failed step's output, for the log, which nothing prunes.
# Postgres quotes the failing data (a member's row, say) on DETAIL and CONTEXT
# lines, their continuation lines and the echoed statement, and an ERROR line
# can quote a value too. So the log keeps only restore.sh's own "[date]" lines
# and the error lines, every quoted string masked; the terminal gets the whole
# output.
log_tail() {
    { grep -E '^\[|ERROR|Error' || true; } \
        | sed -E "s/\"[^\"]*\"/\"…\"/g; s/'[^']*'/'…'/g" \
        | tail -n 40
}

# restore.sh's comparison of the restored copy with the database it replaced,
# and the swap; its closing banner is for a real restore only.
restore_report() {
    sed -n '/^Restored copy,/,/Database restored:/p'
}

# The first restore goes onto a server without the database and only
# renames; the second one, over a migrated copy, swaps.
docker exec "$SANDBOX_CONTAINER" dropdb -U "$SANDBOX_USER" "$SANDBOX_DB"

echo "Restoring backup into sandbox through backups/restore.sh (this may take a minute)..."
{
    echo "## Restore"
    echo ""
    echo "Through \`backups/restore.sh\`, into a new database that then takes the"
    echo "sandbox database's name."
    echo ""
} >> "$OUTPUT_FILE"
if RESTORE_OUTPUT="$(run_restore)"; then
    RESTORE_STATUS="PASS"
    {
        echo "- **Result:** PASS"
        echo ""
        echo '```'
        echo "$RESTORE_OUTPUT" | restore_report
        echo '```'
        echo ""
    } >> "$OUTPUT_FILE"
else
    RESTORE_STATUS="FAIL"
    echo "ERROR: the backup did not restore:" >&2
    echo "$RESTORE_OUTPUT" | tail -n 40 >&2
    {
        echo "- **Result:** FAIL — the backup did not restore. Treat this as an incident."
        echo ""
        echo '```'
        echo "$RESTORE_OUTPUT" | log_tail
        echo '```'
    } >> "$OUTPUT_FILE"
    echo ""
    echo "RESTORE FAILED — the drill did NOT pass. See $OUTPUT_FILE" >&2
    exit 1
fi
RESTORED_TABLES="$(sandbox_query "$SANDBOX_DB" "$TABLE_COUNT_SQL")"

echo "Restore complete. Running row-count comparison..."

# ── Read prod creds (already-exported env on prod, fallback to compose env)
PROD_USER="${POSTGRES_USER:-$(docker exec "$PROD_POSTGRES_CONTAINER" printenv POSTGRES_USER)}"
PROD_DB="${POSTGRES_DB:-$(docker exec "$PROD_POSTGRES_CONTAINER" printenv POSTGRES_DB)}"

# ── Row-count comparison ──────────────────────────────────────────────────
{
    echo "## Row-count comparison"
    echo ""
    echo "| Schema | Table | Sandbox rows | Prod rows | Diff (prod − sandbox) |"
    echo "|---|---|---:|---:|---:|"
} >> "$OUTPUT_FILE"

TOTAL_TABLES=0
LARGE_DIFFS=0

SANDBOX_ROWS="$(table_rows "$SANDBOX_CONTAINER" "$SANDBOX_USER" "$SANDBOX_DB")" || {
    echo "WARNING: could not count the sandbox's rows." >&2
    SANDBOX_ROWS=""
}
PROD_ROWS="$(table_rows "$PROD_POSTGRES_CONTAINER" "$PROD_USER" "$PROD_DB" 2>/dev/null)" || PROD_ROWS=""

# The sandbox's tables, each with its prod count, or n/a where prod has none,
# then the tables only prod has.
while IFS="$(printf '\t')" read -r schema table sandbox_count prod_count; do
    [ -z "$schema" ] && continue
    TOTAL_TABLES=$((TOTAL_TABLES + 1))

    # Digits only before the arithmetic: bash evaluates what it is given, and
    # these come from the app's database.
    if ! [[ "$sandbox_count" =~ ^[0-9]+$ && "$prod_count" =~ ^[0-9]+$ ]]; then
        diff="n/a"
    else
        diff=$((prod_count - sandbox_count))
        # Flag tables whose diff is suspiciously large — operator should
        # eyeball these in the sign-off.
        abs_diff=${diff#-}
        if [ "$abs_diff" -gt 1000 ]; then
            LARGE_DIFFS=$((LARGE_DIFFS + 1))
        fi
        # Prefix positive diffs with + for readability.
        if [ "$diff" -gt 0 ]; then
            diff="+$diff"
        fi
    fi

    printf "| %s | %s | %s | %s | %s |\n" \
        "$schema" "$table" "$sandbox_count" "$prod_count" "$diff" >> "$OUTPUT_FILE"
done < <(awk -F '\t' -v OFS='\t' '
    NR == FNR { if ($3 != "") { prod[$1 OFS $2] = $3; names[++count] = $1 OFS $2 } next }
    $1 != "" {
        restored[$1 OFS $2] = 1
        print $1, $2, ($3 == "" ? "n/a" : $3), (($1 OFS $2) in prod) ? prod[$1 OFS $2] : "n/a"
    }
    END {
        for (i = 1; i <= count; i++)
            if (!(names[i] in restored)) print names[i], "n/a", prod[names[i]]
    }
' <(printf '%s\n' "$PROD_ROWS") <(printf '%s\n' "$SANDBOX_ROWS"))

# A schema only prod has is a farm the backup lacks. The drill can't tell one
# created since the backup from one the dump left out, so it only says so.
MISSING_SCHEMAS=""
MISSING_STATUS="not checked, the live database gave no row counts"
if [ -z "$SANDBOX_ROWS" ]; then
    MISSING_STATUS="not checked, the restored copy gave no row counts"
elif [ -n "$PROD_ROWS" ]; then
    MISSING_SCHEMAS="$(comm -13 \
        <(printf '%s\n' "$SANDBOX_ROWS" | cut -f 1 | sort -u) \
        <(printf '%s\n' "$PROD_ROWS" | cut -f 1 | sort -u) | paste -s -d ' ' -)"
    MISSING_STATUS="${MISSING_SCHEMAS:-none}"
fi
if [ -n "$MISSING_SCHEMAS" ]; then
    echo "WARNING: not in this backup, but in the live database: $MISSING_SCHEMAS" >&2
    echo "  Expected only for a farm created after the backup was taken." >&2
fi

# ── The app against the sandbox ────────────────────────────────────────────
# The erasure replay and the key checks run the live image with the live
# environment, except for keys given in the shell (see "Keys" in the header).
# The container shares only the sandbox's network: it reaches the sandbox
# database on localhost and nothing of the running stack. It logs in as the
# sandbox's app role, as huey logs in as the live one.
#
# Only the huey container's image and environment are read, so a stopped one
# will do. The running one first, and one id only: ``ps -a`` also lists what a
# ``docker compose run huey`` left behind.
HUEY_CONTAINER="$(docker compose ps -q huey 2>/dev/null | head -n 1 || true)"
if [ -z "$HUEY_CONTAINER" ]; then
    HUEY_CONTAINER="$(docker compose ps -aq huey 2>/dev/null | head -n 1 || true)"
fi
if [ -n "$HUEY_CONTAINER" ]; then
    APP_IMAGE="$(docker inspect -f '{{.Config.Image}}' "$HUEY_CONTAINER")"
    APP_ENV_FILE="$(mktemp)"
    docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$HUEY_CONTAINER" \
        > "$APP_ENV_FILE"
fi

# Runs "manage.py $1" in the app's image against the sandbox; stdin is passed
# on. It migrates first: an older backup may predate the code's tables. The
# body is a subshell, so the keys it exports under the app's names end with it;
# docker gets them by name, as ps shows its arguments.
run_app() (
    key_env=(-e SENTRY_DSN=)
    if [ -n "${OFFSERVER_FIELD_ENCRYPTION_KEY:-}" ]; then
        export FIELD_ENCRYPTION_KEY="$OFFSERVER_FIELD_ENCRYPTION_KEY"
        key_env+=(-e FIELD_ENCRYPTION_KEY)
    fi
    if [ -n "${OFFSERVER_INVOICE_HASH_KEY:-}" ]; then
        # No fallbacks unless they are given too: the live ones would hide
        # that the copy lacks them.
        export INVOICE_HASH_KEY="$OFFSERVER_INVOICE_HASH_KEY"
        export INVOICE_HASH_KEY_FALLBACKS="${OFFSERVER_INVOICE_HASH_KEY_FALLBACKS:-}"
        key_env+=(-e INVOICE_HASH_KEY -e INVOICE_HASH_KEY_FALLBACKS)
    fi
    docker run --rm -i \
        --network "container:${SANDBOX_CONTAINER}" \
        --env-file "$APP_ENV_FILE" \
        -e POSTGRES_HOST=127.0.0.1 \
        -e POSTGRES_PORT=5432 \
        -e POSTGRES_DB="$SANDBOX_DB" \
        -e POSTGRES_USER="$SANDBOX_APP_USER" \
        -e POSTGRES_PASSWORD="$SANDBOX_APP_PASSWORD" \
        "${key_env[@]}" \
        --entrypoint sh "$APP_IMAGE" \
        -c "python manage.py migrate_schemas --noinput > /dev/null && python manage.py $1" 2>&1
)

# ── GDPR erasure replay (dry run) ──────────────────────────────────────────
# A real restore is followed by ``replay_gdpr_deletions``, which re-applies
# the erasures made after the backup from the ledger kept outside the
# database (backups/restore.sh prints the command). The dry run against the
# sandbox shows what it would re-apply to THIS backup, and proves the app can
# read the restored data and the ledger at all.
LEDGER_FILE="backups/gdpr-deletion-ledger.jsonl"

{
    echo ""
    echo "## GDPR erasure replay (dry run)"
    echo ""
} >> "$OUTPUT_FILE"

if [ ! -f "$LEDGER_FILE" ]; then
    REPLAY_STATUS="SKIPPED (no ledger)"
    echo "WARNING: $LEDGER_FILE not found — skipping the erasure replay." >&2
    {
        echo "- **Result:** SKIPPED — \`$LEDGER_FILE\` not found. The backup"
        echo "  container writes it every 10 minutes; check"
        echo "  \`docker compose logs backup\`."
    } >> "$OUTPUT_FILE"
elif [ -z "$HUEY_CONTAINER" ]; then
    REPLAY_STATUS="SKIPPED (no huey container)"
    echo "WARNING: huey container not found — skipping the erasure replay." >&2
    {
        echo "- **Result:** SKIPPED — there is no huey container, so there"
        echo "  is no app image and environment to run the replay with."
    } >> "$OUTPUT_FILE"
else
    echo "Dry-running the GDPR erasure replay against the sandbox..."
    if REPLAY_OUTPUT="$(run_app 'replay_gdpr_deletions --dry-run --ledger -' < "$LEDGER_FILE")"; then
        REPLAY_STATUS="PASS"
        echo "  replay dry run OK"
        {
            echo "- **Result:** PASS — the replay read the ledger and the restored data."
            echo "- **Ledger entries:** $(wc -l < "$LEDGER_FILE" | tr -d ' ')"
            echo ""
            echo '```'
            echo "$REPLAY_OUTPUT"
            echo '```'
        } >> "$OUTPUT_FILE"
    else
        REPLAY_STATUS="FAIL"
        REPLAY_FAILED=1
        echo "ERROR: the GDPR erasure replay failed against the sandbox:" >&2
        echo "$REPLAY_OUTPUT" | tail -n 40 >&2
        {
            echo "- **Result:** FAIL — after a real restore, erasures made after this"
            echo "  backup could not be re-applied. Treat this as an incident."
            echo ""
            echo '```'
            echo "$REPLAY_OUTPUT" | log_tail
            echo '```'
        } >> "$OUTPUT_FILE"
    fi
fi

# ── Keys ───────────────────────────────────────────────────────────────────
# See "Keys" in the header. Before the second restore, which replaces the
# database the checks read.

# Runs the check scripts/$1 for the key $2, which comes from $3, logs the
# result and sets KEY_STATUS. The checks print counts, never a value.
check_key() {
    local output verdict
    echo "Checking the restored data with $2, from $3..."
    if output="$(run_app shell < "scripts/$1")"; then
        output="$(grep -E '^(\[|OK:|STOP:|Run )' <<< "$output" || true)"
        verdict="$(grep -v '^\[' <<< "$output" | tail -n 1 || true)"
    else
        echo "$output" | tail -n 40 >&2
        output="$(log_tail <<< "$output")"
        verdict=""
    fi
    case "$verdict" in
        "OK: all 0 "*) KEY_STATUS="NOT PROVEN (the backup holds nothing under this key)" ;;
        "OK:"*) KEY_STATUS="PASS" ;;
        # Values from before the field was encrypted: this release refuses to
        # read them, and they say nothing about the key.
        "Run rotate_field_encryption"*)
            KEY_STATUS="NOT PROVEN (values in plain text, which the app refuses to read)"
            ;;
        *)
            KEY_STATUS="FAIL"
            KEYS_FAILED=1
            ;;
    esac
    echo "  ${KEY_STATUS}"
    {
        echo "- **$2**, from $3: ${KEY_STATUS}"
        case "$verdict" in
            "STOP:"*)
                echo "  The key does not open all of the restored data. If the backup is from"
                echo "  before a rotation of FIELD_ENCRYPTION_KEY, or INVOICE_HASH_KEY was ever"
                echo "  rotated, run the drill again with the retired key added (\"Keys\" in the"
                echo "  header of scripts/restore_drill.sh). Otherwise treat this as an incident."
                ;;
            "")
                echo "  The check did not run to its end; the output below says why. Unless it"
                echo "  names the key as invalid, this says nothing about the key."
                ;;
        esac
        echo ""
        echo '```'
        echo "$output"
        echo '```'
        echo ""
    } >> "$OUTPUT_FILE"
}

LIVE_KEY="the running app, which says nothing about the copy kept off the server"
FIELD_KEY_SOURCE="$LIVE_KEY"
if [ -n "${OFFSERVER_FIELD_ENCRYPTION_KEY:-}" ]; then
    FIELD_KEY_SOURCE="the operator's shell"
fi
INVOICE_KEY_SOURCE="$LIVE_KEY"
if [ -n "${OFFSERVER_INVOICE_HASH_KEY:-}" ]; then
    INVOICE_KEY_SOURCE="the operator's shell"
fi

{
    echo ""
    echo "## Keys"
    echo ""
} >> "$OUTPUT_FILE"
if [ -z "$HUEY_CONTAINER" ]; then
    FIELD_KEY_STATUS="SKIPPED (no huey container)"
    INVOICE_KEY_STATUS="$FIELD_KEY_STATUS"
    echo "WARNING: huey container not found — the keys are not checked." >&2
    echo "- **Result:** SKIPPED — no huey container, so no app image to read the data with." >> "$OUTPUT_FILE"
else
    check_key check_encrypted_values.py "FIELD_ENCRYPTION_KEY" "$FIELD_KEY_SOURCE"
    FIELD_KEY_STATUS="$KEY_STATUS"
    check_key check_invoice_seals.py "INVOICE_HASH_KEY" "$INVOICE_KEY_SOURCE"
    INVOICE_KEY_STATUS="$KEY_STATUS"
fi
[ -z "$APP_ENV_FILE" ] || rm -f "$APP_ENV_FILE"
APP_ENV_FILE=""

# ── Restore over a migrated copy ───────────────────────────────────────────
# See "Restores" in the header. The added objects are what a migration or a
# new tenant adds: a table holding a foreign key into a table of the dump,
# in every schema, and a schema of its own whose table points into public.
{
    echo ""
    echo "## Restore over a migrated copy"
    echo ""
} >> "$OUTPUT_FILE"
echo "Restoring the backup again, over a migrated copy of it..."
MIGRATED_OUTPUT=""
MIGRATED_DETAIL=""
docker exec -i -e PGOPTIONS="$CATALOG_ONLY" "$SANDBOX_CONTAINER" \
    psql -X -q -v ON_ERROR_STOP=1 -U "$SANDBOX_USER" -d "$SANDBOX_DB" <<'SQL' || true
DO $$
DECLARE
    target record;
BEGIN
    FOR target IN
        SELECT DISTINCT ON (n.nspname)
               n.nspname AS schema_name, c.relname AS table_name,
               a.attname AS column_name,
               format_type(a.atttypid, a.atttypmod) AS column_type
        FROM pg_constraint k
        JOIN pg_class c ON c.oid = k.conrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.conkey[1]
        WHERE k.contype = 'p' AND cardinality(k.conkey) = 1
          AND n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND n.nspname !~ '^pg_'
        ORDER BY n.nspname, c.relname
    LOOP
        EXECUTE format(
            'CREATE TABLE %I.restore_drill_extra (id integer PRIMARY KEY, ref %s REFERENCES %I.%I (%I))',
            target.schema_name, target.column_type,
            target.schema_name, target.table_name, target.column_name);
        IF target.schema_name = 'public' THEN
            CREATE SCHEMA restore_drill_tenant;
            EXECUTE format(
                'CREATE TABLE restore_drill_tenant.extra (id integer PRIMARY KEY, ref %s REFERENCES public.%I (%I))',
                target.column_type, target.table_name, target.column_name);
        END IF;
    END LOOP;
END
$$;
SQL
ADDED="$(sandbox_query "$SANDBOX_DB" "$DRILL_OBJECTS_SQL" || echo 0)"
REPLACED_DB=""
if [ "$ADDED" = "0" ]; then
    MIGRATED_DETAIL="no table could be added to restore over"
elif ! MIGRATED_OUTPUT="$(run_restore)"; then
    MIGRATED_DETAIL="restore.sh failed over the migrated copy"
else
    REPLACED_DB="$(sandbox_query postgres \
        "SELECT datname FROM pg_database
         WHERE starts_with(datname, '${SANDBOX_DB}_pre_restore_')
         ORDER BY datname DESC LIMIT 1" || true)"
    LEFT="$(sandbox_query "$SANDBOX_DB" "$DRILL_OBJECTS_SQL" || echo ERR)"
    TABLES="$(sandbox_query "$SANDBOX_DB" "$TABLE_COUNT_SQL" || echo ERR)"
    KEPT="ERR"
    if [ -n "$REPLACED_DB" ]; then
        KEPT="$(sandbox_query "$REPLACED_DB" "$DRILL_OBJECTS_SQL" || echo ERR)"
    fi
    if [ "$LEFT" != "0" ]; then
        MIGRATED_DETAIL="${LEFT} of the added tables are still in ${SANDBOX_DB} after the restore"
    elif [ "$TABLES" != "$RESTORED_TABLES" ]; then
        MIGRATED_DETAIL="${SANDBOX_DB} has ${TABLES} tables after the restore, the backup ${RESTORED_TABLES}"
    elif [ "$KEPT" != "$ADDED" ]; then
        MIGRATED_DETAIL="the replaced database ${REPLACED_DB:-(none)} holds ${KEPT} of the ${ADDED} added tables"
    fi
fi
if [ -z "$MIGRATED_DETAIL" ]; then
    MIGRATED_STATUS="PASS"
    echo "  restore over the migrated copy OK"
    {
        echo "- **Result:** PASS — restored over a database holding ${ADDED} tables the"
        echo "  backup doesn't have, each with a foreign key into it. They are gone from"
        echo "  \`${SANDBOX_DB}\` and kept in the replaced \`${REPLACED_DB}\`."
    } >> "$OUTPUT_FILE"
else
    MIGRATED_STATUS="FAIL"
    MIGRATED_FAILED=1
    echo "ERROR: restore over a migrated copy: ${MIGRATED_DETAIL}" >&2
    if [ -n "$MIGRATED_OUTPUT" ]; then
        echo "$MIGRATED_OUTPUT" | tail -n 40 >&2
    fi
    {
        echo "- **Result:** FAIL — ${MIGRATED_DETAIL}. A real restore meets a live"
        echo "  database like this one. Treat this as an incident."
        if [ -n "$MIGRATED_OUTPUT" ]; then
            echo ""
            echo '```'
            echo "$MIGRATED_OUTPUT" | log_tail
            echo '```'
        fi
    } >> "$OUTPUT_FILE"
fi

# ── Media archive verification ─────────────────────────────────────────────
# backups/backup.sh verifies the media tar only as far as ``tar -t`` (a
# listing). This step actually unpacks it, so a drill produces evidence that
# BOTH halves of a backup restore — the DB and the uploaded documents.
#
# The extract target is a throwaway docker volume removed by the exit trap. It
# is never media_volume: that holds the live uploads, and the drill must not be
# able to write anywhere near them. The archive is mounted read-only, and
# neither container has a network.
MEDIA_ARCHIVE="${MEDIA_ARCHIVE:-$(ls -t backups/*_media_*.tar.gz.gpg 2>/dev/null | pick_artifact || true)}"

{
    echo ""
    echo "## Media archive verification"
    echo ""
} >> "$OUTPUT_FILE"

if [ -z "$MEDIA_ARCHIVE" ]; then
    MEDIA_STATUS="SKIPPED (none present)"
    echo "No *_media_*.tar.gz.gpg under ./backups/ — skipping media verification."
    {
        echo "- **Result:** SKIPPED — no \`*_media_*.tar.gz.gpg\` under \`./backups/\`."
        echo "- A deployment with no uploads yet legitimately has none, so this does"
        echo "  not fail the drill."
    } >> "$OUTPUT_FILE"
elif [ ! -f "$MEDIA_ARCHIVE" ]; then
    MEDIA_STATUS="FAIL (no such file)"
    MEDIA_FAILED=1
    echo "ERROR: media archive not found: $MEDIA_ARCHIVE" >&2
    {
        echo "- **Result:** FAIL — \`$MEDIA_ARCHIVE\` does not exist."
    } >> "$OUTPUT_FILE"
elif [ -z "${BACKUP_ENCRYPTION_KEY:-}" ]; then
    MEDIA_STATUS="SKIPPED (BACKUP_ENCRYPTION_KEY not set)"
    echo "WARNING: BACKUP_ENCRYPTION_KEY not set — cannot verify $MEDIA_ARCHIVE" >&2
    {
        echo "- **Result:** SKIPPED — \`BACKUP_ENCRYPTION_KEY\` not set, so"
        echo "  \`$MEDIA_ARCHIVE\` could not be decrypted."
        echo "- The media half of this backup is therefore **unverified**. Re-run with"
        echo "  the passphrase exported to get a complete drill."
    } >> "$OUTPUT_FILE"
elif [ -z "$HUEY_CONTAINER" ]; then
    MEDIA_STATUS="SKIPPED (no huey container)"
    echo "WARNING: huey container not found — cannot verify $MEDIA_ARCHIVE" >&2
    {
        echo "- **Result:** SKIPPED — there is no huey container, so there is"
        echo "  no app image to unpack the archive with."
        echo "- The media half of this backup is therefore **unverified**."
    } >> "$OUTPUT_FILE"
else
    MEDIA_MTIME=$(date -r "$MEDIA_ARCHIVE" '+%Y-%m-%d %H:%M:%S')
    MEDIA_APP_IMAGE="$(docker inspect -f '{{.Config.Image}}' "$HUEY_CONTAINER")"
    MEDIA_NAME="$(basename "$MEDIA_ARCHIVE")"
    MEDIA_SOURCE="$(cd "$(dirname "$MEDIA_ARCHIVE")" && pwd)/${MEDIA_NAME}"
    MEDIA_SCRATCH_VOLUME="jasmin-restore-drill-media-$$"
    echo "Verifying media archive: $MEDIA_ARCHIVE"
    echo "  unpacking into the docker volume $MEDIA_SCRATCH_VOLUME (removed on exit)"
    docker volume create "$MEDIA_SCRATCH_VOLUME" > /dev/null

    # Step 3 in the header of backups/restore.sh, with a scratch volume in
    # place of media_volume: the backup image decrypts, and tar runs in the
    # app's image as its own user with every capability dropped, as the huey
    # service runs. A new volume takes /app/media's owner from the image, as
    # media_volume did. The passphrase reaches docker through its environment
    # and gpg on a pipe: on a command line ``ps`` shows it. The containers log
    # nothing: the first one's output is the decrypted archive, which docker's
    # log driver would otherwise keep a copy of. Their label lets the exit trap
    # find them.
    if BACKUP_ENCRYPTION_KEY="$BACKUP_ENCRYPTION_KEY" docker run --rm --network none \
            --log-driver none --label "jasmin-restore-drill=$$" \
            -e BACKUP_ENCRYPTION_KEY \
            -v "${MEDIA_SOURCE}:/backups/${MEDIA_NAME}:ro" \
            --entrypoint sh "$BACKUP_IMAGE" -c \
            'set -o pipefail; printf "%s\n" "$BACKUP_ENCRYPTION_KEY" | gpg --batch --quiet --decrypt --passphrase-fd 0 "/backups/$1" | gunzip' \
            sh "$MEDIA_NAME" \
         | docker run --rm -i --network none --cap-drop ALL \
            --log-driver none --label "jasmin-restore-drill=$$" \
            --security-opt no-new-privileges \
            -v "${MEDIA_SCRATCH_VOLUME}:/app/media" \
            --entrypoint tar "$MEDIA_APP_IMAGE" -C /app/media -xf -; then
        # The host's user cannot read a docker volume, so one read-only
        # container reports on it: the file count, the size, then the
        # top-level directories, one line each. backup.sh runs
        # ``tar -C /app/media -cf - .``, so the immediate subdirectories of
        # the extract root are the per-tenant media roots.
        media_report="$(docker run --rm --network none --cap-drop ALL \
            --label "jasmin-restore-drill=$$" \
            -v "${MEDIA_SCRATCH_VOLUME}:/app/media:ro" \
            --entrypoint sh "$MEDIA_APP_IMAGE" -c \
            'find /app/media -type f | wc -l; du -sh /app/media | cut -f1; find /app/media -mindepth 1 -maxdepth 1 -type d -exec basename {} \; | sort | tr "\n" " "' \
            || true)"
        media_files="$(sed -n 1p <<< "$media_report" | tr -d ' ')"
        media_size="$(sed -n 2p <<< "$media_report" | tr -d ' ')"
        media_top_dirs="$(sed -n '3s/ *$//p' <<< "$media_report")"
        [ -n "$media_top_dirs" ] || media_top_dirs="(none — archive has no top-level directories)"

        MEDIA_STATUS="PASS"
        echo "  decrypted + unpacked OK — $media_files files"
        {
            echo "- **Result:** PASS — decrypts, gunzips and untars cleanly, as the app's"
            echo "  own user with all capabilities dropped (step 3 in the header of"
            echo "  backups/restore.sh)."
            echo "- **Archive:** \`$MEDIA_ARCHIVE\`"
            echo "- **Archive mtime:** $MEDIA_MTIME"
            echo "- **Files extracted:** $media_files"
            echo "- **Unpacked size:** $media_size"
            echo "- **Top-level directories (per-tenant media roots):** $media_top_dirs"
        } >> "$OUTPUT_FILE"
    else
        MEDIA_STATUS="FAIL"
        MEDIA_FAILED=1
        echo "ERROR: media archive failed to decrypt/unpack: $MEDIA_ARCHIVE" >&2
        {
            echo "- **Result:** FAIL — \`$MEDIA_ARCHIVE\` did not decrypt, gunzip and untar."
            echo "- **Archive mtime:** $MEDIA_MTIME"
            echo "- Treat this as an incident. The DB half may be fine, but the uploaded"
            echo "  documents (invoice / delivery-note PDFs, e-invoice XML, consent"
            echo "  documents, share imports) are NOT recoverable from this archive."
        } >> "$OUTPUT_FILE"
    fi
fi

{
    echo ""
    echo "## Summary"
    echo ""
    echo "- Restore (backups/restore.sh): **$RESTORE_STATUS**"
    echo "- Tables compared: **$TOTAL_TABLES**"
    echo "- Tables with diff > ±1000 rows: **$LARGE_DIFFS** (eyeball these in sign-off)"
    echo "- Schemas missing from the backup: **$MISSING_STATUS** (expected only for a farm created since)"
    echo "- GDPR erasure replay (dry run): **$REPLAY_STATUS**"
    echo "- FIELD_ENCRYPTION_KEY, from ${FIELD_KEY_SOURCE}: **$FIELD_KEY_STATUS**"
    echo "- INVOICE_HASH_KEY, from ${INVOICE_KEY_SOURCE}: **$INVOICE_KEY_STATUS**"
    echo "- Restore over a migrated copy: **$MIGRATED_STATUS**"
    echo "- Media archive: **$MEDIA_STATUS**"
    echo ""
    echo "## Sign-off"
    echo ""
    echo "<!-- Edit the block below after reviewing the diff above. -->"
    echo "- **Outcome:** PASS | FAIL"
    echo "- **Notes:**"
    echo ""
} >> "$OUTPUT_FILE"

echo ""
echo "Drill complete."
echo "Log: $OUTPUT_FILE"
echo ""
echo "Next steps:"
echo "  1. Review the row-count table, the erasure replay, the keys, the restore over"
echo "     a migrated copy and the media verification result"
echo "  2. Fill in the sign-off block (Outcome: PASS / FAIL + notes)"
echo "  3. Mark the \"Restore-from-backup drill\" item of the super-admin ops checklist"
echo "     done, with the outcome and the log's file name in the notes"

if [ "$REPLAY_FAILED" -ne 0 ]; then
    echo ""
    echo "GDPR ERASURE REPLAY FAILED — the drill did NOT pass. See $OUTPUT_FILE" >&2
fi
if [ "$KEYS_FAILED" -ne 0 ]; then
    echo ""
    echo "THE KEY CHECK FAILED — the drill did NOT pass. See $OUTPUT_FILE" >&2
fi
if [ "$MIGRATED_FAILED" -ne 0 ]; then
    echo ""
    echo "RESTORE OVER A MIGRATED COPY FAILED — the drill did NOT pass. See $OUTPUT_FILE" >&2
fi
if [ "$MEDIA_FAILED" -ne 0 ]; then
    echo ""
    echo "MEDIA VERIFICATION FAILED — the drill did NOT pass. See $OUTPUT_FILE" >&2
fi
if [ "$REPLAY_FAILED" -ne 0 ] || [ "$KEYS_FAILED" -ne 0 ] \
        || [ "$MIGRATED_FAILED" -ne 0 ] || [ "$MEDIA_FAILED" -ne 0 ]; then
    exit 1
fi
