#!/bin/sh
set -eu

# ── Configuration ──────────────────────────────────────────────
BACKUP_DIR="/backups"
# Uploaded media tree (invoice / delivery-note PDFs, e-invoice XML, tenant
# logos). Mounted read-only into the backup service; empty/absent -> skipped.
MEDIA_DIR="${MEDIA_DIR:-/app/media}"
SCHEDULE="${BACKUP_SCHEDULE:-0 2 * * *}"
# Reject a dump smaller than this many bytes as a failed/empty backup.
BACKUP_MIN_BYTES="${BACKUP_MIN_BYTES:-1000}"
# The absolute path this script is installed at (see backups/Dockerfile). The
# crontab line MUST use it — a bare "/backup.sh" would exec a nonexistent path
# and scheduled backups would silently never run.
SELF="/usr/local/bin/backup.sh"

# Retention: the nightly run prunes everything this script writes. The dumps and
# media archives in ${BACKUP_DIR} (the "Local retention" section), their off-host
# copies ("Off-host retention") and the app log copies ("App log copy"). huey
# mounts the directory read-only.

DB_HOST="${POSTGRES_HOST:-postgres}"
DB_PORT="${POSTGRES_PORT:-5432}"
DB_NAME="${POSTGRES_DB}"
DB_USER="${POSTGRES_USER}"

export PGPASSWORD="${POSTGRES_PASSWORD}"
# The app's role, when there is one, owns the database and may create schemas
# and functions in it. Every session here looks names up in pg_catalog only, so
# no operator or function the app put elsewhere runs with the superuser's rights.
export PGOPTIONS="-c search_path=pg_catalog"

# GDPR: encryption passphrase (required)
BACKUP_ENCRYPTION_KEY="${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY must be set}"

# Optional off-host push. The rclone config lives at /backups/rclone.conf (the
# ./backups mount), created with
#   docker compose run --rm --entrypoint rclone backup --config /backups/rclone.conf config
# An sftp remote, such as a storage box, also needs the server's host keys
# pinned, or rclone hands the backups to any server that answers under its
# name. rclone looks them up by the host and port in the remote's section of
# rclone.conf, so scan exactly those, on the host:
#   ssh-keyscan -p <port> <host> > backups/<remote>_known_hosts
#   ssh-keygen -lf backups/<remote>_known_hosts
# Compare those fingerprints with the ones the provider publishes, then:
#   docker compose run --rm --entrypoint rclone backup --config /backups/rclone.conf \
#       config update <remote> known_hosts_file /backups/<remote>_known_hosts
#   docker compose run --rm --entrypoint rclone backup --config /backups/rclone.conf lsd <remote>:
# A key that doesn't match fails every push with "knownhosts: key is unknown",
# which only warns, so check the push after the provider changes its keys.
# With RCLONE_REMOTE (e.g. "storagebox:jasmin-backups") and
# RCLONE_CONFIG=/backups/rclone.conf set in .env, every freshly written,
# already-encrypted artifact is copied off-host. Unset -> local-only backups.
RCLONE_REMOTE="${RCLONE_REMOTE:-}"
# Set when an off-host copy fails, or the old ones there can't be deleted;
# report_to_monitor turns it into a "down" heartbeat.
OFFSITE_FAILED=0
# Set when a backup run's GDPR-ledger export or its encryption fails, or a
# tenant's log can't be read; a "down" heartbeat too, since a restore replays
# erasures from that ledger.
LEDGER_FAILED=0
# Set when a nightly run could not copy the app's log, or push the copies.
APP_LOG_FAILED=0
# Set when a nightly run could not delete the expired backups on this host.
PRUNE_FAILED=0

# Optional Uptime Kuma push monitor, e.g. http://uptime-kuma:3001/api/push/<token>
# (any query string is dropped and rebuilt). Unset -> no heartbeat.
KUMA_PUSH_BACKUP_URL="${KUMA_PUSH_BACKUP_URL:-}"

# ── Helpers ────────────────────────────────────────────────────
# The passphrase reaches gpg on a pipe, never on its command line, which ``ps``
# shows to everyone on the host while gpg runs.
# Encrypt stdin -> $1 with the shared AES256 passphrase. Stdin carries the
# data, so the passphrase comes in on fd 3: the pipe arrives as stdin, moves to
# fd 3, and fd 4 hands the data back to stdin.
encrypt_gpg() {
    { printf '%s\n' "$BACKUP_ENCRYPTION_KEY" \
        | gpg --batch --yes --symmetric --cipher-algo AES256 \
            --passphrase-fd 3 --output "$1" 3<&0 0<&4 4<&-; } 4<&0
}

# Decrypt $1 to stdout with the shared passphrase.
decrypt_gpg() {
    printf '%s\n' "$BACKUP_ENCRYPTION_KEY" \
        | gpg --batch --quiet --decrypt --passphrase-fd 0 "$1"
}

# Copy $1 off-host if RCLONE_REMOTE is configured. rclone reads its config
# file's path from RCLONE_CONFIG by itself.
push_offsite() {
    [ -n "$RCLONE_REMOTE" ] || return 0
    echo "[$(date)] Pushing $(basename "$1") → ${RCLONE_REMOTE}"
    # Best-effort: a failed off-host push must NOT discard the verified local
    # backup or (in the scheduled case) abort before cron is installed. Warn
    # loudly instead — provisioning + verifying the first real push is the
    # operator go-live step.
    rclone copyto "$1" "${RCLONE_REMOTE}/$(basename "$1")" \
        || { echo "[$(date)] WARN: off-host push of $(basename "$1") failed" >&2; OFFSITE_FAILED=1; }
}

# Heartbeat to the Uptime Kuma push monitor: "up" after a verified backup
# whose ledger export, off-host pushes, app log copy and cleanup all went
# through, "down" when one of them failed. A failed run sends nothing (set -e
# ends a nightly run first; the startup run reports only after a dump or the
# media step, with the tenants read and every step succeeded), so the monitor
# alerts once its interval passes. The startup run copies no app log and cleans
# nothing up, so its "up" says nothing about either: one that failed reports
# "down" again the next night.
# The push itself is best-effort: a short timeout, and a failure is a warning,
# never a failed backup.
report_to_monitor() {
    [ -n "$KUMA_PUSH_BACKUP_URL" ] || return 0
    if [ "$LEDGER_FAILED" -ne 0 ]; then
        query="status=down&msg=GDPR%20ledger%20export%20failed"
    elif [ "$OFFSITE_FAILED" -ne 0 ]; then
        query="status=down&msg=off-host%20push%20or%20cleanup%20failed"
    elif [ "$APP_LOG_FAILED" -ne 0 ]; then
        query="status=down&msg=app%20log%20copy%20failed"
    elif [ "$PRUNE_FAILED" -ne 0 ]; then
        query="status=down&msg=cleanup%20of%20old%20backups%20failed"
    else
        query="status=up&msg=OK"
    fi
    wget -q -T 10 -O /dev/null "${KUMA_PUSH_BACKUP_URL%%\?*}?${query}" 2>/dev/null \
        || echo "[$(date)] WARN: heartbeat to the backup monitor failed" >&2
}

# ── DB backup ──────────────────────────────────────────────────
# Succeeds when the dump $1 decrypts with the current key, decompresses, and
# ends with pg_dump's completion trailer (absent on a truncated dump).
dump_is_complete() {
    decrypt_gpg "$1" 2>/dev/null \
        | gunzip \
        | tail -n 5 \
        | grep -q 'PostgreSQL database dump complete'
}

# A dump or archive is written as <name>.partial and gets its name only once
# it is verified: the prune and the stale-backup alert go by the name, and a
# file a crash cut short must never count as that day's backup. A .partial a
# killed run left is removed by the next night's run: after twelve hours no run
# can still be writing it.
remove_stale_partials() {
    find "$BACKUP_DIR" -maxdepth 1 -type f -name '*.partial' -mmin +720 \
        -exec rm -f {} \; 2>/dev/null || true
}

# $1, optional, labels the file: "predeploy" writes
# <db>_predeploy_<timestamp>.sql.gz.gpg. The prune reads only the
# timestamp, so a labelled dump is retained like any other.
do_backup() {
    TIMESTAMP=$(date +%Y%m%d_%H%M%S)
    FILENAME="${DB_NAME}${1:+_$1}_${TIMESTAMP}.sql.gz.gpg"
    FINAL_PATH="${BACKUP_DIR}/${FILENAME}"
    FILEPATH="${FINAL_PATH}.partial"
    remove_stale_partials

    echo "[$(date)] Starting encrypted DB backup → ${FILENAME}"

    # The script sets no ``pipefail``, so the ``if`` below sees only gpg's exit
    # status, and a pg_dump that dies mid-stream would pass it as a truncated
    # but "successful" dump. The guard is the post-write verification: the dump
    # is accepted only if it (a) clears a sanity-floor size and (b) decrypts,
    # decompresses, and ends with pg_dump's completion trailer (absent on a
    # truncated dump).
    if ! pg_dump \
            -h "$DB_HOST" \
            -p "$DB_PORT" \
            -U "$DB_USER" \
            -d "$DB_NAME" \
            --no-owner \
            --no-acl \
            --clean \
            --if-exists \
          | gzip \
          | encrypt_gpg "$FILEPATH"; then
        rm -f "$FILEPATH"
        echo "[$(date)] ERROR: DB backup pipeline failed for ${FILENAME}" >&2
        return 1
    fi
    # 644, not 600: this container runs as root, so 600 would lock the HOST
    # user out of the bind-mounted file and the unprivileged restore drill
    # (scripts/restore_drill.sh) fails with EACCES. The artifact is AES256
    # ciphertext — the security boundary is BACKUP_ENCRYPTION_KEY, not the
    # file mode.
    chmod 644 "$FILEPATH"

    SIZE_BYTES=$(stat -c %s "$FILEPATH" 2>/dev/null || echo 0)
    if [ "$SIZE_BYTES" -lt "$BACKUP_MIN_BYTES" ]; then
        rm -f "$FILEPATH"
        echo "[$(date)] ERROR: ${FILENAME} is only ${SIZE_BYTES}B (< ${BACKUP_MIN_BYTES}); discarding" >&2
        return 1
    fi

    if ! dump_is_complete "$FILEPATH"; then
        rm -f "$FILEPATH"
        echo "[$(date)] ERROR: ${FILENAME} failed integrity/completion check; discarding" >&2
        return 1
    fi
    if ! mv "$FILEPATH" "$FINAL_PATH"; then
        rm -f "$FILEPATH"
        echo "[$(date)] ERROR: cannot give ${FILENAME} its name; discarding" >&2
        return 1
    fi

    SIZE=$(du -h "$FINAL_PATH" | cut -f1)
    echo "[$(date)] DB backup complete + verified: ${FILENAME} (${SIZE})"
    push_offsite "$FINAL_PATH"
}

# ── GDPR deletion ledger ───────────────────────────────────────
# Every tenant's ``gdpr_deletionlog`` lives in the database, so restoring a
# backup rolls it back together with the personal data the logged erasures
# removed. This keeps a copy outside the database for the replay
# (``manage.py replay_gdpr_deletions``): one JSON line per erasure, merged
# into the existing file so that no entry is ever dropped, not even when a
# restore took it out of the database. The email column leaves only as its
# SHA-256; an encrypted copy goes off-host whenever the ledger changed.
LEDGER_FILE="${BACKUP_DIR}/gdpr-deletion-ledger.jsonl"
# Held for the whole export: the nightly run, the 10-minute one and restore.sh
# each start one, and two at once would interleave their writes.
LEDGER_LOCK="${BACKUP_DIR}/.gdpr-deletion-ledger.lock"
# There while the newest encrypted copy has not reached the off-host remote, so
# the next run pushes it again even when the ledger is unchanged.
LEDGER_UNPUSHED="${LEDGER_FILE}.gpg.unpushed"
# The encrypted copy this host pushed last, as pushed. The .gpg itself can't
# tell: someone may have put a copy fetched from the remote in its place.
LEDGER_PUSHED="${LEDGER_FILE}.gpg.pushed"

# The tables below hold rows the app writes, in a database the app owns. Each
# is read in a transaction that locks it first, so nothing can drop, rename or
# replace it before the read, and only while it is a plain table: reading a
# view the app put under its name would run the app's code with this login's
# rights.

# The tenant schemas, one per line.
tenant_schemas_sql() {
    cat <<'SQL'
BEGIN;
LOCK TABLE public.tenants_tenant IN ACCESS SHARE MODE;
SELECT relkind = 'r' AS is_table FROM pg_class
WHERE oid = 'public.tenants_tenant'::regclass \gset
\if :is_table
SELECT schema_name FROM public.tenants_tenant
WHERE schema_name <> 'public' ORDER BY schema_name;
\else
DO $$ BEGIN RAISE EXCEPTION 'public.tenants_tenant is not a table'; END $$;
\endif
COMMIT;
SQL
}

# Prints the tenant schemas, one per line; fails when they can't be listed.
tenant_schemas() {
    tenant_schemas_sql | psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
        -q -At -v ON_ERROR_STOP=1
}

ledger_sql() {
    # One row per erasure, keys sorted by jsonb: the same row always prints
    # the same line, so ``sort -u`` merges repeated exports. The schema comes
    # in as the psql variable ``schema``, which psql quotes: the app chose it.
    cat <<'SQL'
BEGIN;
LOCK TABLE :"schema".gdpr_deletionlog IN ACCESS SHARE MODE;
SELECT c.relkind = 'r' AS is_table FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = :'schema' AND c.relname = 'gdpr_deletionlog' \gset
\if :is_table
SELECT ((to_jsonb(t) - 'user_email' - 'description') || jsonb_build_object(
    'schema', :'schema',
    'email_sha256', CASE WHEN coalesce(t.user_email, '') <> ''
        THEN encode(sha256(convert_to(lower(trim(t.user_email)), 'UTF8')), 'hex') END
))::text FROM :"schema".gdpr_deletionlog t;
\else
DO $$ BEGIN RAISE EXCEPTION 'gdpr_deletionlog is not a table'; END $$;
\endif
COMMIT;
SQL
}

# Runs ledger_sql on the tenant schema $1 as the role the app logs in as, which
# owns the tables: to_jsonb calls a column type's own cast to json, and one the
# app's role made must not run with the superuser's rights. In UTC, so a
# timestamp prints the same way on every run.
read_tenant_ledger() {
    if [ -n "${APP_DB_USER:-}" ]; then
        ledger_sql | PGPASSWORD="${APP_DB_PASSWORD:-}" PGTZ=UTC \
            psql -h "$DB_HOST" -p "$DB_PORT" -U "$APP_DB_USER" -d "$DB_NAME" \
            -q -At -v ON_ERROR_STOP=1 -v schema="$1"
    else
        ledger_sql | PGTZ=UTC \
            psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
            -q -At -v ON_ERROR_STOP=1 -v schema="$1"
    fi
}

# Prints the ledger's lines and those of the file $1, sorted and without
# repeats.
merged_ledger() {
    {
        if [ -f "$LEDGER_FILE" ]; then
            cat "$LEDGER_FILE"
        fi
        cat "$1"
    } | sort -u
}

# Merges the off-host ledger into this one, through the scratch directory $1,
# before a new copy replaces it there. A rebuilt host starts with an empty
# /backups, and a directory brought back from an older copy lacks the newest
# erasures: pushed as it is, either ledger would take entries out of the only
# record a restore replays. Fails unless the off-host copy was merged or the
# remote holds none.
absorb_offsite_ledger() {
    [ -n "$RCLONE_REMOTE" ] || return 0
    offsite_name="$(basename "$LEDGER_FILE").gpg"
    listing_status=0
    listing=$(rclone lsf "$RCLONE_REMOTE" --files-only --include "$offsite_name" 2>"$1/lsf.err") \
        || listing_status=$?
    # 3 is rclone's "directory not found": nothing was ever pushed there.
    if [ "$listing_status" -eq 3 ]; then
        return 0
    fi
    if [ "$listing_status" -ne 0 ]; then
        cat "$1/lsf.err" >&2 2>/dev/null || true
        return 1
    fi
    [ -n "$listing" ] || return 0
    rclone copyto "${RCLONE_REMOTE}/${offsite_name}" "$1/offsite.gpg" || return 1
    if ! decrypt_gpg "$1/offsite.gpg" > "$1/offsite"; then
        # After a change of BACKUP_ENCRYPTION_KEY the copy this host pushed
        # last no longer decrypts. It holds nothing the ledger lacks, so the
        # next push may replace it with one under the new key. Any other copy
        # may hold entries nothing else has.
        if [ -f "$LEDGER_FILE" ] && [ -f "$LEDGER_PUSHED" ] \
                && cmp -s "$1/offsite.gpg" "$LEDGER_PUSHED"; then
            return 0
        fi
        return 1
    fi
    # Like the merge in write_gdpr_ledger: one the disk cut short fails, or
    # differs from a second one that writes nothing.
    merged_ledger "$1/offsite" > "$1/absorbed" || return 1
    merged_ledger "$1/offsite" | cmp -s - "$1/absorbed" || return 1
    if ! cmp -s "$1/absorbed" "$LEDGER_FILE"; then
        chmod 644 "$1/absorbed" || return 1
        mv "$1/absorbed" "$LEDGER_FILE" || return 1
        echo "[$(date)] GDPR deletion ledger: took in entries only the off-host copy held, now $(wc -l < "$LEDGER_FILE") entries"
    fi
}

# Prints the command that moves aside an off-host ledger whose key is lost.
# No run replaces a copy it can't read, so that one stays until it is moved.
print_move_aside_command() {
    offsite_copy="${RCLONE_REMOTE}/$(basename "$LEDGER_FILE").gpg"
    echo "    docker compose exec backup rclone moveto ${offsite_copy} ${offsite_copy}.unreadable" >&2
}

# Encrypts the ledger and copies that off-host. The encryption is written in
# the scratch directory $1 and moved into place only once complete, so a failed
# one leaves the older copy, which the next run then finds behind the ledger.
publish_ledger() {
    if ! absorb_offsite_ledger "$1"; then
        echo "[$(date)] ERROR: GDPR ledger: cannot read the off-host copy at ${RCLONE_REMOTE} (unreachable, or encrypted with another key); nothing replaces it this run" >&2
        echo "  Encrypted with a key that is lost: move it aside, and the next run pushes this host's ledger:" >&2
        print_move_aside_command
        LEDGER_FAILED=1
        return 1
    fi
    if ! encrypt_gpg "$1/ledger.gpg" < "$LEDGER_FILE" \
            || ! chmod 644 "$1/ledger.gpg" \
            || ! mv "$1/ledger.gpg" "${LEDGER_FILE}.gpg"; then
        echo "[$(date)] ERROR: GDPR ledger: encryption failed; no off-host copy this run" >&2
        LEDGER_FAILED=1
        return 1
    fi
    failed_before=$OFFSITE_FAILED
    OFFSITE_FAILED=0
    push_offsite "${LEDGER_FILE}.gpg"
    if [ "$OFFSITE_FAILED" -eq 0 ]; then
        rm -f "$LEDGER_UNPUSHED"
        # Without a remote push_offsite succeeds too, and nothing was pushed.
        if [ -n "$RCLONE_REMOTE" ] && ! cp "${LEDGER_FILE}.gpg" "$LEDGER_PUSHED"; then
            echo "[$(date)] WARN: GDPR ledger: cannot write ${LEDGER_PUSHED}; after a change of BACKUP_ENCRYPTION_KEY the off-host copy then has to be moved aside by hand" >&2
        fi
    elif ! true > "$LEDGER_UNPUSHED"; then
        echo "[$(date)] WARN: GDPR ledger: cannot write ${LEDGER_UNPUSHED}; the push is retried only once the ledger changes" >&2
    fi
    OFFSITE_FAILED=$((failed_before | OFFSITE_FAILED))
}

# Writes the ledger through the scratch directory $1. With $2 "strict", a
# tenant whose log could not be read fails the export, once what could be read
# is merged, and LEDGER_SKIPPED_FILE, when set, receives those schemas, one
# per line.
write_gdpr_ledger() {
    rows="$1/rows"
    part="$1/part"
    merged="$1/merged"
    skipped=0
    skipped_schemas=""
    # Nothing here relies on set -e, which the callers that carry on after a
    # failed export (export_gdpr_ledger || LEDGER_FAILED=1) turn off. A write a
    # full disk cut short must never replace the ledger: its copy goes off-host
    # too, and the entries only the ledger still holds would be lost. ``true``, not
    # ``:``: a failed redirect on that special built-in ends the whole script.
    if ! true > "$rows"; then
        echo "[$(date)] ERROR: GDPR ledger: cannot write ${rows}; the ledger stays as it is" >&2
        return 1
    fi
    # A host without a ledger starts from the off-host one. While that can't be
    # read, none is written: restore.sh takes a ledger that is there for the
    # whole record, and this one would hold only what the database has.
    if [ ! -f "$LEDGER_FILE" ]; then
        # A ledger started now need not hold what this host pushed before.
        rm -f "$LEDGER_PUSHED" || return 1
        if ! absorb_offsite_ledger "$1"; then
            echo "[$(date)] ERROR: GDPR ledger: this host has no ledger, and the off-host copy at ${RCLONE_REMOTE} can't be read (unreachable, or encrypted with another key); none is written." >&2
            echo "  Unreachable: run again once it answers. To start a ledger from this database alone" >&2
            echo "  until then, without the erasures only the off-host copy holds:" >&2
            echo "    docker compose exec -e RCLONE_REMOTE= backup /usr/local/bin/backup.sh ledger --strict" >&2
            echo "  Once it answers, take the off-host copy in, and run the erasure replay again when" >&2
            echo "  this reports entries taken in (the scheduled runs do so only with the next erasure):" >&2
            echo "    docker compose exec backup /usr/local/bin/backup.sh ledger --strict" >&2
            echo "  Encrypted with a key that is lost: move it aside, then write a ledger from this" >&2
            echo "  database and push it:" >&2
            print_move_aside_command
            echo "    docker compose exec backup /usr/local/bin/backup.sh ledger --strict" >&2
            return 1
        fi
    # A restore replays the ledger as it stands, and one in a directory brought
    # back from an older copy lacks the newest erasures: its refresh takes the
    # off-host one in first.
    elif [ "$2" = "strict" ] && ! absorb_offsite_ledger "$1"; then
        echo "[$(date)] WARN: GDPR ledger: the off-host copy at ${RCLONE_REMOTE} can't be read; the ledger holds what this host recorded" >&2
    fi
    schemas=$(tenant_schemas) \
        || { echo "[$(date)] ERROR: GDPR ledger: cannot list tenant schemas" >&2; return 1; }
    while read -r schema; do
        [ -n "$schema" ] || continue
        # A psql that fails may have printed part of a line, so a schema joins
        # the rows only once it has been read in full.
        if ! read_tenant_ledger "$schema" > "$part"; then
            echo "[$(date)] WARN: GDPR ledger: could not read ${schema}.gdpr_deletionlog; its new entries wait for the next run" >&2
            skipped=1
            LEDGER_FAILED=1
            skipped_schemas="${skipped_schemas}${schema}
"
        elif ! cat "$part" >> "$rows"; then
            echo "[$(date)] ERROR: GDPR ledger: cannot write ${rows}; the ledger stays as it is" >&2
            return 1
        fi
    done <<EOF
$schemas
EOF
    # A merge the disk cut short fails, or differs from a second one that
    # writes nothing.
    if ! merged_ledger "$rows" > "$merged" || ! merged_ledger "$rows" | cmp -s - "$merged"; then
        echo "[$(date)] ERROR: GDPR ledger: cannot write the merged ledger; the ledger stays as it is" >&2
        return 1
    fi
    if [ -f "$LEDGER_FILE" ] && cmp -s "$merged" "$LEDGER_FILE"; then
        # Unchanged, but an encryption or a push that failed before is
        # tried again.
        if [ ! -f "${LEDGER_FILE}.gpg" ] || [ "$LEDGER_FILE" -nt "${LEDGER_FILE}.gpg" ] \
                || [ -f "$LEDGER_UNPUSHED" ]; then
            publish_ledger "$1" || true
        fi
    else
        # 644 like the dumps: the host user reads it for the restore drill,
        # and it holds ids and hashes, no names or addresses.
        chmod 644 "$merged"
        if ! mv "$merged" "$LEDGER_FILE"; then
            echo "[$(date)] ERROR: GDPR ledger: cannot replace ${LEDGER_FILE}; it stays as it is" >&2
            return 1
        fi
        echo "[$(date)] GDPR deletion ledger updated: $(wc -l < "$LEDGER_FILE") entries"
        publish_ledger "$1" || true
    fi
    # 3, not 1: what could be read is merged, which restore.sh tells apart
    # from an export that wrote nothing. It compares the schemas with those
    # its first refresh skipped, so a 3 without them would let a newly
    # unreadable tenant through: that is a 1.
    if [ "$skipped" -eq 1 ] && [ "$2" = "strict" ]; then
        echo "[$(date)] ERROR: GDPR ledger: a tenant's log could not be read (above); the strict export fails" >&2
        if [ -n "${LEDGER_SKIPPED_FILE:-}" ] \
                && ! printf '%s' "$skipped_schemas" > "$LEDGER_SKIPPED_FILE"; then
            echo "[$(date)] ERROR: GDPR ledger: cannot write ${LEDGER_SKIPPED_FILE}" >&2
            return 1
        fi
        return 3
    fi
}

# $1, optional: "strict" (see write_gdpr_ledger).
export_gdpr_ledger() {
    # Opened by a regular built-in first: a redirect that fails on the
    # compound command below would end the whole script.
    if ! true >> "$LEDGER_LOCK"; then
        echo "[$(date)] ERROR: GDPR ledger: cannot open ${LEDGER_LOCK}; the ledger stays as it is" >&2
        return 1
    fi
    ledger_status=0
    # fd 9 is open only inside the braces, so crond, exec'd after the startup
    # export, holds no lock.
    {
        if ! flock -n 9; then
            echo "[$(date)] GDPR ledger: another export is running; waiting for it"
        fi
        if ! flock 9; then
            echo "[$(date)] ERROR: GDPR ledger: cannot lock ${LEDGER_LOCK}; the ledger stays as it is" >&2
            ledger_status=1
        else
            # Under the lock, scratch files still here are ones a killed run
            # left, or the fixed-name ones an older backup image writes.
            rm -rf "${BACKUP_DIR}"/.gdpr-ledger-scratch.*
            rm -f "${LEDGER_FILE}.rows" "${LEDGER_FILE}.part" "${LEDGER_FILE}.new"
            if ! scratch=$(mktemp -d "${BACKUP_DIR}/.gdpr-ledger-scratch.XXXXXX"); then
                echo "[$(date)] ERROR: GDPR ledger: cannot create a scratch directory in ${BACKUP_DIR}; the ledger stays as it is" >&2
                ledger_status=1
            else
                write_gdpr_ledger "$scratch" "${1:-}" || ledger_status=$?
                rm -rf "$scratch"
            fi
        fi
    } 9>> "$LEDGER_LOCK"
    return "$ledger_status"
}

# ── Media backup ───────────────────────────────────────────────
# Succeeds when the archive $1 decrypts with the current key, decompresses,
# and lists cleanly.
archive_is_complete() {
    decrypt_gpg "$1" 2>/dev/null \
        | gunzip \
        | tar -tf - >/dev/null 2>&1
}

# Succeeds when the backup filesystem has room for a new media archive: 1.5
# times the size of the newest one free, or of the media tree while there is
# none. That filesystem usually holds the database volume too, and an archive
# that outgrows it fails only once the disk is full.
media_space_ok() {
    newest=""
    for archive in "${BACKUP_DIR}/${DB_NAME}"_media_*.tar.gz.gpg; do
        if [ -f "$archive" ]; then
            newest="$archive"
        fi
    done
    reference_kb=$(du -sk "${newest:-$MEDIA_DIR}" 2>/dev/null | cut -f1)
    free_kb=$(df -Pk "$BACKUP_DIR" 2>/dev/null | awk 'NR == 2 { print $4 }')
    # A malformed operand in the arithmetic below would end the whole script,
    # even when the caller handles a failure.
    for kb in "$reference_kb" "$free_kb"; do
        case "$kb" in
            '' | *[!0-9]*)
                echo "[$(date)] WARN: cannot measure the room for a media archive on ${BACKUP_DIR}; writing it unchecked" >&2
                return 0
                ;;
        esac
    done
    needed_kb=$((reference_kb * 3 / 2))
    if [ "$free_kb" -lt "$needed_kb" ]; then
        echo "[$(date)] ERROR: ${free_kb} KiB free on ${BACKUP_DIR}, a media archive needs about ${needed_kb} KiB; not writing one" >&2
        return 1
    fi
}

do_media_backup() {
    # Media contains PII (invoice PDFs etc.) → encrypt with the same AES256 key.
    # Skipped when the media dir is absent or empty (nothing to protect yet).
    if [ ! -d "$MEDIA_DIR" ] || [ -z "$(ls -A "$MEDIA_DIR" 2>/dev/null)" ]; then
        echo "[$(date)] No media at ${MEDIA_DIR}; skipping media backup"
        return 0
    fi
    # First, so that the space check counts what a killed run's file frees.
    remove_stale_partials
    media_space_ok || return 1

    TIMESTAMP=$(date +%Y%m%d_%H%M%S)
    FILENAME="${DB_NAME}_media_${TIMESTAMP}.tar.gz.gpg"
    FINAL_PATH="${BACKUP_DIR}/${FILENAME}"
    FILEPATH="${FINAL_PATH}.partial"

    echo "[$(date)] Starting encrypted media backup → ${FILENAME}"

    if ! tar -C "$MEDIA_DIR" -cf - . \
          | gzip \
          | encrypt_gpg "$FILEPATH"; then
        rm -f "$FILEPATH"
        echo "[$(date)] ERROR: media backup pipeline failed for ${FILENAME}" >&2
        return 1
    fi
    # 644 for the same reason as the DB dump above: ciphertext + host-side
    # readability for the unprivileged restore drill.
    chmod 644 "$FILEPATH"

    if ! archive_is_complete "$FILEPATH"; then
        rm -f "$FILEPATH"
        echo "[$(date)] ERROR: ${FILENAME} failed integrity check; discarding" >&2
        return 1
    fi
    if ! mv "$FILEPATH" "$FINAL_PATH"; then
        rm -f "$FILEPATH"
        echo "[$(date)] ERROR: cannot give ${FILENAME} its name; discarding" >&2
        return 1
    fi

    SIZE=$(du -h "$FINAL_PATH" | cut -f1)
    echo "[$(date)] Media backup complete + verified: ${FILENAME} (${SIZE})"
    push_offsite "$FINAL_PATH"
}

# ── Local retention ────────────────────────────────────────────
# Reads the paths of dumps and media archives on stdin and prints those to
# delete on the day $1 (YYYYMMDD, UTC), going by the day in their name. Every
# one stays for 30 days, then the last of each ISO week until it is a year old.
# Dumps and media archives count separately, and the newest of each kind stays
# at any age: while backups fail, it is the last one left. A name without the
# timestamp this script writes is never printed.
expired_local_backups() {
    awk -v today="$1" '
        # Counts days so that int((days + 1) / 7) is the same for one ISO week.
        function days(stamp,  y, m, d) {
            y = substr(stamp, 1, 4) + 0
            m = substr(stamp, 5, 2) + 0
            d = substr(stamp, 7, 2) + 0
            if (m < 3) { y--; m += 12 }
            return 365 * y + int(y / 4) - int(y / 100) + int(y / 400) \
                + int((153 * (m - 3) + 2) / 5) + d
        }
        BEGIN {
            D = "[0-9]"
            stamp_form = "._" D D D D D D D D "_" D D D D D D "$"
        }
        /\.(sql|tar)\.gz\.gpg$/ {
            kind = substr($0, length($0) - 9, 3)
            stem = substr($0, 1, length($0) - 11)
            if (stem !~ stamp_form) next
            stamp = substr(stem, length(stem) - 14)
            if (stamp > newest[kind]) { newest[kind] = stamp; newest_path[kind] = $0 }
            age = days(today) - days(stamp)
            if (age <= 30) next
            if (age > 365) { old[++count] = $0; old_kind[count] = kind; next }
            week = kind int((days(stamp) + 1) / 7)
            if (!(week in best)) { best[week] = stamp; best_path[week] = $0 }
            else if (stamp > best[week]) {
                print best_path[week]
                best[week] = stamp; best_path[week] = $0
            }
            else print
        }
        END {
            for (i = 1; i <= count; i++)
                if (old[i] != newest_path[old_kind[i]]) print old[i]
        }'
}

# Called with ``||``, so ``set -e`` is off in here.
prune_local_backups() {
    if ! prune_day=$(date -u +%Y%m%d) \
            || ! local_backups=$(find "$BACKUP_DIR" -maxdepth 1 -type f -name '*.gz.gpg') \
            || ! expired=$(printf '%s\n' "$local_backups" | expired_local_backups "$prune_day"); then
        echo "[$(date)] WARN: cannot tell which backups in ${BACKUP_DIR} have expired; none deleted" >&2
        return 1
    fi
    local_prune_status=0
    while IFS= read -r expired_path; do
        [ -n "$expired_path" ] || continue
        echo "[$(date)] Deleting $(basename "$expired_path"): past its retention"
        rm -f "$expired_path" || local_prune_status=1
    done <<EOF
$expired
EOF
    return "$local_prune_status"
}

# ── Off-host retention ─────────────────────────────────────────
# Deletes this database's dumps and media archives from the remote once they
# are a year old, by the day in their name. A name this script doesn't write
# stays, another database's included, and so does everything while the remote
# takes no new backup. Called with ``||``, so ``set -e`` is off in here.
prune_offsite_backups() {
    [ -n "$RCLONE_REMOTE" ] || return 0
    [ "$OFFSITE_FAILED" -eq 0 ] || return 0
    prune_status=0
    if ! oldest_backup_day=$(date -u -d "@$(($(date -u +%s) - 365 * 86400))" +%Y%m%d) \
            || [ -z "$oldest_backup_day" ] \
            || ! listing=$(rclone lsf --files-only --include "${DB_NAME}_*.sql.gz.gpg" \
                --include "${DB_NAME}_*.tar.gz.gpg" "$RCLONE_REMOTE"); then
        prune_status=1
    else
        week_ago=$(date -u -d "@$(($(date -u +%s) - 7 * 86400))" +%Y%m%d)
        for kind in sql tar; do
            expired=""
            recent=0
            for name in $listing; do
                stamp=${name%".${kind}.gz.gpg"}
                [ "$stamp" != "$name" ] || continue
                stamp=${stamp#"${DB_NAME}_"}
                stamp=${stamp#predeploy_}
                stamp=${stamp#media_}
                case "$stamp" in
                    [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]) ;;
                    *) continue ;;
                esac
                backup_day=${stamp%_*}
                if [ "$backup_day" -lt "$oldest_backup_day" ]; then
                    expired="$expired $name"
                elif [ "$backup_day" -le "$week_ago" ]; then
                    recent=1
                fi
            done
            [ -n "$expired" ] || continue
            # With no backup of this kind from the past year, these are the last
            # ones: the media volume was lost, or the clock runs more than a year
            # ahead. One counts from a week on, so that the backups written under
            # such a clock allow a deletion only after a week of "down" heartbeats.
            if [ "$recent" -eq 0 ]; then
                echo "[$(date)] WARN: ${RCLONE_REMOTE} holds no *.${kind}.gz.gpg between a week and a year old; the older ones stay" >&2
                prune_status=1
                continue
            fi
            for name in $expired; do
                echo "[$(date)] Deleting ${name} from ${RCLONE_REMOTE}: older than a year"
                rclone deletefile "${RCLONE_REMOTE}/${name}" || prune_status=1
            done
        done
    fi
    if [ "$prune_status" -ne 0 ]; then
        echo "[$(date)] WARN: did not delete every backup older than a year from ${RCLONE_REMOTE}" >&2
    fi
    return "$prune_status"
}

# ── App log copy ───────────────────────────────────────────────
# In production backend and huey write their log lines to one file per UTC day
# on the logs volume as well (core/day_log_file.py), mounted here at
# APP_LOG_DIR. The journal that holds the same lines is capped, shared with the
# gateway's access log and lost with the host, so every finished day is kept
# for a year as ${APP_LOG_COPY_DIR}/app_<YYYYMMDD>.log.gz.gpg, and off-host
# under logs/. To read a day:
#   docker compose exec -T backup sh -c 'printf "%s\n" "$BACKUP_ENCRYPTION_KEY" \
#       | gpg --batch --quiet --decrypt --passphrase-fd 0 "/backups/logs/$1" \
#       | gunzip' sh app_<YYYYMMDD>.log.gz.gpg
APP_LOG_DIR="${APP_LOG_DIR:-/app/logs}"
APP_LOG_COPY_DIR="${BACKUP_DIR}/logs"

# Succeeds when the copy $1 decrypts with the current key and unpacks to
# exactly the day file $2.
app_log_copy_matches() {
    decrypt_gpg "$1" 2>/dev/null | gunzip 2>/dev/null | cmp -s - "$2"
}

# The oldest day whose copy is kept. Counted from the day in the name, not from
# when the copy was written: the privacy text promises that sign-in lines go
# after a year at the latest, also those of a day that was copied late.
oldest_kept_app_log_day() {
    date -u -d "@$(($(date -u +%s) - 363 * 86400))" +%Y%m%d
}

# Succeeds when the copy named $1 holds a day before $2.
app_log_copy_is_older_than() {
    copy_day=${1#app_}
    copy_day=${copy_day%%[!0-9]*}
    [ "${#copy_day}" -eq 8 ] && [ "$copy_day" -lt "$2" ]
}

# Encrypts every finished day on the volume and removes its file once the copy
# unpacks to the same bytes. A night that was missed needs no catching up: the
# next run takes every finished day it finds. Called with ``||``, so ``set -e``
# is off in here and every step checks its own status.
copy_app_log() {
    if [ ! -d "$APP_LOG_DIR" ]; then
        echo "[$(date)] No app log at ${APP_LOG_DIR}; skipping its copy"
        return 0
    fi
    if ! mkdir -p "$APP_LOG_COPY_DIR"; then
        echo "[$(date)] ERROR: cannot create ${APP_LOG_COPY_DIR}" >&2
        return 1
    fi
    app_log_status=0
    # A killed run's. A run started by hand beside the nightly one can take its
    # .partial away: both then fail their check, the day's file stays, and the
    # next run copies it.
    rm -f "${APP_LOG_COPY_DIR}"/*.partial
    # UTC, as in the files' names.
    today=$(date -u +%Y%m%d)
    for day_file in "${APP_LOG_DIR}"/app_[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9].log; do
        [ -f "$day_file" ] || continue
        day=${day_file##*/app_}
        day=${day%.log}
        # Today's file is still being written.
        [ "$day" -lt "$today" ] || continue
        copy="${APP_LOG_COPY_DIR}/app_${day}.log.gz.gpg"
        # The mark the app writes when a day's file is full; another of its
        # processes may still have added lines after it, a traceback's say.
        if grep -qxF 'day file full: the later lines of this day are in the journal only' "$day_file"; then
            echo "[$(date)] ERROR: the app log of ${day} reached its size limit; its later lines are in the journal only" >&2
            app_log_status=1
        fi
        if [ -f "$copy" ]; then
            # A run that was killed between naming the copy and removing the
            # file left both. A copy of anything else is never replaced.
            if ! app_log_copy_matches "$copy" "$day_file"; then
                echo "[$(date)] ERROR: $(basename "$copy") does not unpack to ${day_file} (other lines, or written with another BACKUP_ENCRYPTION_KEY); both stay. Rename the copy, and the next run copies the day again. Under this name it is still pushed, and deleted after a year:" >&2
                echo "    docker compose exec backup mv -n /backups/logs/app_${day}.log.gz.gpg /backups/logs/app_${day}_1.log.gz.gpg" >&2
                app_log_status=1
                continue
            fi
        elif ! gzip -c "$day_file" | encrypt_gpg "${copy}.partial" \
                || ! app_log_copy_matches "${copy}.partial" "$day_file" \
                || ! mv "${copy}.partial" "$copy"; then
            rm -f "${copy}.partial"
            echo "[$(date)] ERROR: cannot copy the app log of ${day}; its file stays on the volume" >&2
            app_log_status=1
            continue
        fi
        # The check read the copy from memory; a crash after the next line must
        # not leave the day in neither place.
        if ! sync "$copy" || ! rm -f "$day_file"; then
            echo "[$(date)] ERROR: the app log of ${day} is copied, but its file stays on the volume" >&2
            app_log_status=1
        fi
    done
    if oldest_day=$(oldest_kept_app_log_day) && [ -n "$oldest_day" ]; then
        for copy in "${APP_LOG_COPY_DIR}"/app_*.log.gz.gpg; do
            [ -f "$copy" ] || continue
            if app_log_copy_is_older_than "$(basename "$copy")" "$oldest_day"; then
                rm -f "$copy" || app_log_status=1
            fi
        done
    else
        echo "[$(date)] ERROR: cannot tell which app log copies are older than a year" >&2
        app_log_status=1
    fi
    # huey writes a line every hour (disk.space), so a healthy volume holds
    # today's file, or right after midnight UTC the copy just made of
    # yesterday's. Neither means the app's user cannot write the volume, or the
    # settings no longer name the file.
    if [ ! -f "${APP_LOG_DIR}/app_${today}.log" ] \
        && [ -z "$(find "$APP_LOG_COPY_DIR" -maxdepth 1 -type f -name 'app_*.log.gz.gpg' -mmin -1200)" ]; then
        echo "[$(date)] ERROR: backend and huey write no app log to ${APP_LOG_DIR}" >&2
        app_log_status=1
    fi
    return "$app_log_status"
}

# Sends the copies the remote lacks, so a push that failed heals the next
# night, and deletes the remote ones older than a year.
push_app_log() {
    [ -n "$RCLONE_REMOTE" ] || return 0
    [ -d "$APP_LOG_COPY_DIR" ] || return 0
    if ! rclone copy --include 'app_*.log.gz.gpg' "$APP_LOG_COPY_DIR" "${RCLONE_REMOTE}/logs"; then
        echo "[$(date)] WARN: off-host push of the app log copies failed" >&2
        return 1
    fi
    listing_status=0
    listing=$(rclone lsf --files-only --include 'app_*.log.gz.gpg' "${RCLONE_REMOTE}/logs") \
        || listing_status=$?
    # 3 is rclone's "directory not found": no day is finished yet, so nothing
    # was ever pushed there.
    if [ "$listing_status" -eq 3 ]; then
        return 0
    fi
    push_status=0
    if [ "$listing_status" -ne 0 ] || ! oldest_day=$(oldest_kept_app_log_day) || [ -z "$oldest_day" ]; then
        push_status=1
    else
        for name in $listing; do
            if app_log_copy_is_older_than "$name" "$oldest_day"; then
                rclone deletefile "${RCLONE_REMOTE}/logs/${name}" || push_status=1
            fi
        done
    fi
    if [ "$push_status" -ne 0 ]; then
        echo "[$(date)] WARN: cannot delete the app log copies older than a year from ${RCLONE_REMOTE}/logs" >&2
    fi
    return "$push_status"
}

# ── Scheduled startup ──────────────────────────────────────────
# After a host reboot the Docker daemon starts the containers on its own,
# without compose's depends_on, so the database may still be starting. Fails
# once it has not accepted connections for about a minute.
wait_for_db() {
    attempts=0
    until pg_isready -q -t 2 -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME"; do
        attempts=$((attempts + 1))
        if [ "$attempts" -ge 30 ]; then
            return 1
        fi
        sleep 2
    done
}

# Prints a backup in BACKUP_DIR that matches the name pattern $1, was written
# in the last 20 hours and passes the check $2; fails when there is none. The
# check decrypts it with the current key, so a file a killed run left behind
# does not count, and neither does one encrypted with a key that has since
# been rotated: a container started with a new key backs up with it at once.
recent_backup() {
    while IFS= read -r candidate; do
        [ -n "$candidate" ] || continue
        if "$2" "$candidate" </dev/null; then
            echo "$candidate"
            return 0
        fi
        echo "[$(date)] WARN: $(basename "$candidate") fails verification (truncated, or encrypted with another key); not counting it as a recent backup" >&2
    done <<EOF
$(find "$BACKUP_DIR" -maxdepth 1 -type f -name "$1" -mmin -1200)
EOF
    return 1
}

# ── Entrypoint ─────────────────────────────────────────────────
# The huey container mounts the directory read-only: its non-root user checks
# the newest backups for the stale-backup alert and reads the ledger. It gets in
# through BACKUP_GID, which docker-compose.yml adds to that user as a
# supplementary group: 2750 lets the group list the directory and change nothing
# in it, keeps the bind-mounted directory's host owner in for
# scripts/restore_drill.sh, and closes it to everyone else, so the 644 files
# inside are readable only by those two. The setgid bit hands the group on to
# every file and directory created inside.
BACKUP_GID="${BACKUP_GID:-61000}"
case "$BACKUP_GID" in
    '' | *[!0-9]*)
        echo "[$(date)] ERROR: BACKUP_GID must be a numeric group id, got '${BACKUP_GID}'" >&2
        exit 2
        ;;
esac
mkdir -p "$BACKUP_DIR"
chgrp "$BACKUP_GID" "$BACKUP_DIR"
chmod 2750 "$BACKUP_DIR"

case "${1:-scheduled}" in
    now)
        # Run a single backup immediately. The app log's days are encrypted
        # first: a failed dump ends the run, and their plaintext must not wait
        # on the volume for as many nights as that goes on. They are pushed
        # after the dump, which a slow remote must not hold up, and before the
        # media archive, which ends the run while the disk has no room for it.
        copy_app_log || APP_LOG_FAILED=1
        # Before the dump: on a full disk the dump fails and ends the run, and
        # only this frees room for the next one.
        prune_local_backups || PRUNE_FAILED=1
        do_backup
        push_app_log || APP_LOG_FAILED=1
        do_media_backup
        prune_offsite_backups || OFFSITE_FAILED=1
        export_gdpr_ledger || LEDGER_FAILED=1
        report_to_monitor
        ;;
    ledger)
        # Refresh the GDPR deletion ledger (cron, and restore.sh before it
        # restores and before it swaps). --strict, restore.sh's, exits 3 when
        # a tenant's log could not be read but the rest was merged, and names
        # those tenants in LEDGER_SKIPPED_FILE.
        case "${2:-}" in
            '') export_gdpr_ledger ;;
            --strict) export_gdpr_ledger strict ;;
            *)
                echo "Usage: backup.sh ledger [--strict]" >&2
                exit 2
                ;;
        esac
        ;;
    predeploy)
        # The database right before a deploy migrates it
        # (scripts/deploy.sh); the nightly run covers media and the ledger.
        do_backup predeploy
        ;;
    scheduled)
        # One backup on startup, then cron; no dump while the database holds no
        # tenant. No startup step may end the script: the restart policy would
        # rerun it in a loop, a full dump on every pass, and crond, with the
        # nightly backup and the ledger export, would never start. The scheduled
        # run retries a failed step instead.
        wait_for_db \
            || echo "[$(date)] WARN: ${DB_HOST}:${DB_PORT} still refuses connections; trying the startup backup anyway" >&2
        ok=1
        wrote=0
        dump_unknown=0
        # A restart or a deploy adds no copy of what a backup from the last 20
        # hours already holds; a deploy's predeploy dump counts as one.
        if recent=$(recent_backup "${DB_NAME}_*.sql.gz.gpg" dump_is_complete); then
            echo "[$(date)] $(basename "$recent") is recent and verifies; no startup DB dump"
        # A database without a tenant is a new host's, or a rebuilt one's before
        # its restore: its dump would go off-host under a newer name than every
        # real one. Tenants that can't be listed mean a database the backend has
        # not migrated yet, or one no dump could read either.
        elif ! tenants=$(tenant_schemas); then
            dump_unknown=1
            echo "[$(date)] WARN: cannot list the tenants of ${DB_NAME} (above): a new database has no such table until the backend has migrated it, and one that holds tenants is not answering. No startup DB dump and no heartbeat; the run at '${SCHEDULE}' dumps it" >&2
        elif [ -z "$tenants" ]; then
            echo "[$(date)] ${DB_NAME} holds no tenant yet; no startup DB dump"
        else
            wrote=1
            do_backup || ok=0
        fi
        if recent=$(recent_backup "${DB_NAME}_media_*.tar.gz.gpg" archive_is_complete); then
            echo "[$(date)] $(basename "$recent") is recent and verifies; no startup media archive"
        else
            wrote=1
            do_media_backup || ok=0
        fi
        export_gdpr_ledger || LEDGER_FAILED=1
        if [ "$ok" -eq 1 ]; then
            # A pass that only reused recent backups has nothing to report:
            # an "up" would cover a failed off-host push of the run that wrote
            # them. Neither has one that could not tell whether a dump was due.
            [ "$wrote" -eq 0 ] || [ "$dump_unknown" -eq 1 ] || report_to_monitor
        else
            echo "[$(date)] ERROR: startup backup FAILED (see above); starting cron anyway, the run at '${SCHEDULE}' tries again" >&2
        fi
        # The jobs write to crond's own output, PID 1 after the exec below, so
        # every run reaches ``docker compose logs`` and the journal and outlives
        # the container.
        echo "${SCHEDULE} ${SELF} now >> /proc/1/fd/1 2>&1" > /etc/crontabs/root
        # The ledger every 10 minutes, so an erasure reaches it (and its
        # off-host copy) long before the next nightly backup.
        echo "*/10 * * * * ${SELF} ledger >> /proc/1/fd/1 2>&1" >> /etc/crontabs/root
        echo "[$(date)] Cron scheduled: ${SCHEDULE} (GDPR ledger every 10 minutes)"
        exec crond -f -l 2
        ;;
    *)
        # Not a fallback to "scheduled": that one never returns.
        echo "Usage: backup.sh [now | ledger [--strict] | predeploy | scheduled]" >&2
        exit 2
        ;;
esac
