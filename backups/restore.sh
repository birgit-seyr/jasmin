#!/bin/sh
set -eu

# ── Restore an encrypted backup — SQL restore only ─────────────
# Usage: sh /backups/restore.sh /backups/<backup_file>.sql.gz.gpg
#
# This script runs in the backup image (postgres-client + gnupg) and
# performs ONLY the database restore. It is reachable inside the
# ``backup`` service at ``/backups/restore.sh`` via the bind mount; run it
# through ``sh``, as the file has no executable bit.
#
# A dump is never replayed over the live database: its DROP statements carry
# no CASCADE, so they fail on what was added since the dump was taken — a
# table in a tenant schema, a foreign key into a dumped table, a new tenant's
# schema. The dump goes into a new database, <db>_restore, instead. Only
# once that restore has finished and the swap is confirmed do the two
# databases change names, in one transaction: the live one becomes
# <db>_pre_restore_<UTC time> and <db>_restore becomes <db>. The replaced
# database stays until it is dropped by hand; the script prints how, and how
# to swap back. A restore that fails drops <db>_restore and leaves <db> as it
# was. No other database on the server is touched, GlitchTip's included.
# The server needs room for a second full copy of the database, and the
# container's own filesystem ($TMPDIR, default /tmp) room for the decrypted
# dump while the script runs. Before it unpacks the dump, the script refuses
# a disk with less room free than the live database and twice the unpacked
# dump together (-e ALLOW_LOW_DISK=1 overrides it); before it creates the
# copy, a dump that drops, creates or connects to whole databases (pg_dump
# --create, pg_dumpall), which backup.sh never writes. One restore runs at a
# time: a second refuses to start, and so do deploy.sh and rollback.sh, which
# would recreate the container it runs in.
#
# The whole procedure, from the repo root on the host:
#
#   0. Only when the restore undoes a deploy (the newest *_predeploy_* dump,
#      after a bad migration). Skip this step when deploy.sh itself stopped at
#      the migrations: the release before is then still the one marked
#      "← running". Otherwise first switch back to the release that ran
#      before it, with ./scripts/rollback.sh <release>. In the list a bare
#      ./scripts/rollback.sh prints, newest first, it is the release right
#      below the one marked "← running". Don't go by the dump's time:
#      deploy.sh tags the new build before it takes the predeploy dump, so
#      the release tagged just before the dump is the bad one itself. The
#      prompt lists the bad release's migrations as unknown and warns about
#      dropped or renamed columns: answer y, since the restore replaces that
#      database, and go on with step 1 at once, because the switch starts
#      backend and huey on the damaged database. Without the switch, the
#      replay in step 4 migrates with the image huey runs, and the backend
#      migrates when it starts, so the bad release would apply its
#      migrations to the restored database again.
#   1. docker compose stop backend huey
#      Nothing may write to the database while it is replaced or stay
#      connected to it through the swap, and nothing may serve the personal
#      data the restore brings back before step 4 has erased it again. The
#      script cannot verify this: the app holds a connection only while a
#      request or a task runs, so an idle app shows no session, and once the
#      names swap its next connection opens the restored copy.
#   2. docker compose exec backup sh /backups/restore.sh /backups/<file>.sql.gz.gpg
#      Refreshes the GDPR deletion ledger from the live database first, then
#      restores into <db>_restore, as the app's database role when
#      APP_DB_USER is set (postgres/app_db_role.sh), prints its schemas and a
#      few row counts next to the live database's, and swaps once "swap" is
#      typed at the prompt, which asks for backend and huey to be stopped.
#      Without a terminal (exec -T, a script), -e CONFIRM_SWAP=1 confirms
#      instead; with neither, the script stops before the swap and <db> stays
#      as it was.
#      The swap refuses while sessions are connected to <db>, or when one
#      connects in the few seconds it then watches. Once the app is stopped,
#      -e TERMINATE_SESSIONS=1 ends the sessions left, such as a psql shell
#      or the nightly pg_dump. Right before the swap the ledger is refreshed
#      once more, and the swap refuses when that reaches less than the first
#      refresh did: a tenant whose deletion log could be read at the start
#      and no longer can, or a refresh that fails outright after one that
#      worked (backup.sh ledger --strict, which names the tenants it could
#      not read; the backup.sh of an older image, such as a rollback starts,
#      can't, and the script warns that it then can't tell). A restored copy
#      without tables is never swapped in.
#   3. Only when the media volume is lost or damaged: unpack the media archive
#      taken with that backup (<db>_media_<timestamp>.tar.gz.gpg), BEFORE
#      step 4 — the erasure replay deletes the files of everyone erased since:
#        docker compose exec -T backup sh -c \
#            'set -o pipefail; printf "%s\n" "$BACKUP_ENCRYPTION_KEY" | gpg --batch --quiet --decrypt --passphrase-fd 0 "/backups/$1" | gunzip' \
#            sh <db>_media_<timestamp>.tar.gz.gpg \
#          | docker compose run --rm --no-deps -T --entrypoint tar huey \
#              -C /app/media -xf -
#      The backup service mounts the media volume read-only, so a one-off huey
#      container unpacks it, as the service's own user: the volume and every
#      file in it belong to that user, and root has no way in there, since the
#      service drops all capabilities. tar adds and overwrites; it deletes
#      nothing.
#   4. Re-apply the erasures made after the backup — printed at the end. The
#      swap marks the restored database with a comment, and backend and huey
#      refuse to start on it until a real run of the replay, not a --dry-run,
#      has removed the mark. Without a ledger (ALLOW_MISSING_GDPR_LEDGER=1)
#      there is nothing to replay and no mark. A replay run by a release that
#      doesn't know the mark leaves it; remove it by hand then:
#        docker compose exec -e PGOPTIONS='-c search_path=pg_catalog' postgres sh -c \
#            'psql -U "$POSTGRES_USER" -d postgres -c "COMMENT ON DATABASE \"$POSTGRES_DB\" IS NULL"'
#   5. Check that the keys in .env open the restored data, before the app
#      starts:
#        docker compose run --rm --no-deps -T --entrypoint python huey \
#            manage.py shell < scripts/check_encrypted_values.py
#      "unreadable" means the backup is older than a rotation of
#      FIELD_ENCRYPTION_KEY: append the retired key from the password manager
#      (FIELD_ENCRYPTION_KEY=<current>,<retired>) and run the check again. Once
#      the app runs, rotate_field_encryption re-encrypts the values and the
#      retired key can go from .env again; never run it while a value is
#      unreadable. If step 4 stops on an unreadable value, append the key and
#      repeat step 4. "plain text" means the backup is older than the
#      encryption of that field: this release can't read such a value, and
#      rotate_field_encryption can't either. scripts/check_invoice_seals.py,
#      run the same way, checks INVOICE_HASH_KEY; an earlier one goes into
#      INVOICE_HASH_KEY_FALLBACKS.
#   6. Tell every farm what the restore undid, before the app starts and an
#      office can start a billing run or finalize a document; the list is
#      printed at the end. What went out stays out: a direct debit the bank
#      already has counts as not collected and would be sent again, and the
#      numbers of invoices and delivery notes finalized since the backup are
#      given out a second time. The end names the runs and documents, read
#      from the replaced database; copy them before closing the terminal.
#      When that database is gone, can't be read or had lost data itself, the
#      files written since show which they are, unless the media volume was
#      lost too:
#        docker compose exec backup find /app/media -type f -newer /backups/<file>.sql.gz.gpg
#      The list leaves out files written while the backup ran, and proves
#      nothing if the backup file was copied here since. To go by the time in
#      its name (UTC), when the backup started, replace -newer <file> with
#      -mmin -<minutes from that time until now>.
#   7. docker compose up -d backend huey && docker compose restart gateway
#      (nginx resolves the backend once, at startup, and it may come back on
#      a new address).
#   8. Once the restored data has proven good, drop the replaced database
#      with the command printed at the end. It holds personal data no later
#      erasure reaches, as does a copy a run left unswapped or a swap back
#      kept; every deploy lists them until they are dropped.
#
# GDPR: the restore rolls every tenant's ``gdpr_deletionlog`` back with the
# data, so the replay reads the copy kept outside the database,
# /backups/gdpr-deletion-ledger.jsonl (``backup.sh ledger``). It runs in a
# Python/Django container, because this image has none. After losing the host,
# fetch the off-host copy first and decrypt it into place:
#   rclone copyto <remote>/gdpr-deletion-ledger.jsonl.gpg /backups/gdpr-deletion-ledger.jsonl.gpg
#   printf '%s\n' "$BACKUP_ENCRYPTION_KEY" | gpg --batch --decrypt --passphrase-fd 0 \
#       --output /backups/gdpr-deletion-ledger.jsonl /backups/gdpr-deletion-ledger.jsonl.gpg
# (the passphrase goes in on a pipe: on gpg's command line ``ps`` would show it)
# ───────────────────────────────────────────────────────────────

BACKUP_FILE="${1:?Usage: sh /backups/restore.sh <backup_file.sql.gz.gpg>}"

DB_HOST="${POSTGRES_HOST:-postgres}"
DB_PORT="${POSTGRES_PORT:-5432}"
DB_NAME="${POSTGRES_DB}"
DB_USER="${POSTGRES_USER}"

export PGPASSWORD="${POSTGRES_PASSWORD}"
# The app's role, when there is one, owns the database and may create schemas
# and functions in it. Every session here looks names up in pg_catalog only, so
# no operator or function the app put elsewhere runs with the superuser's rights.
export PGOPTIONS="-c search_path=pg_catalog"
BACKUP_ENCRYPTION_KEY="${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY must be set}"
if [ -n "${APP_DB_USER:-}" ] && [ -z "${APP_DB_PASSWORD:-}" ]; then
    echo "[$(date)] ERROR: APP_DB_USER is set but APP_DB_PASSWORD is empty; the dump loads as that role" >&2
    exit 1
fi

BACKUP_DIR="/backups"
LEDGER_FILE="${BACKUP_DIR}/gdpr-deletion-ledger.jsonl"

# The database the dump goes into, and the name the swap gives the live one.
RESTORE_DB="${DB_NAME}_restore"
REPLACED_DB="${DB_NAME}_pre_restore_$(date -u +%Y%m%d_%H%M%S)"
# Where the printed swap back puts the restored copy: a name no run drops,
# since the copy then holds what the app wrote to it.
SWAPPED_BACK_DB="${DB_NAME}_restored_$(date -u +%Y%m%d_%H%M%S)"
# Postgres cuts a longer name to 63 bytes with no more than a notice, and the
# commands printed at the end would then name a database that doesn't exist.
# SWAPPED_BACK_DB is the shorter of the two.
if [ "${#REPLACED_DB}" -gt 63 ]; then
    echo "[$(date)] ERROR: the database name ${DB_NAME} is too long for ${REPLACED_DB}" >&2
    exit 1
fi
# Statements on whole databases run from the maintenance database: no session
# can rename or drop the database it is connected to.
ADMIN_DB="postgres"
if [ "$DB_NAME" = "postgres" ]; then
    ADMIN_DB="template1"
fi

# Held until the script ends: a second run would drop the copy this one fills
# or is about to swap in, and fill it with its own dump.
RESTORE_LOCK="${BACKUP_DIR}/.restore.lock"
exec 8>> "$RESTORE_LOCK"
if ! flock -n 8; then
    echo "[$(date)] ERROR: another restore is running (it holds ${RESTORE_LOCK}); nothing done." >&2
    exit 1
fi

# The comment the swap puts on the restored copy. While a database carries it,
# backend and huey refuse to start on it (docker_entrypoint.sh), and a real run
# of replay_gdpr_deletions removes it. One word: it travels as a psql variable.
REPLAY_PENDING_MARK="jasmin:erasure-replay-pending"

# ── Helpers ────────────────────────────────────────────────────
# psql on the database $1, without a psqlrc or a pager, stopping at the first
# error. SQL that uses -v variables comes on stdin: psql fills them in there,
# never in a -c command.
run_psql() {
    psql_database="$1"
    shift
    psql -X -q -P pager=off -v ON_ERROR_STOP=1 \
        -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$psql_database" "$@"
}

admin_psql() {
    run_psql "$ADMIN_DB" "$@"
}

# psql on the database $1 as the app's role, APP_DB_USER, the same way.
app_psql() {
    psql_database="$1"
    shift
    PGPASSWORD="$APP_DB_PASSWORD" psql -X -q -P pager=off -v ON_ERROR_STOP=1 \
        -h "$DB_HOST" -p "$DB_PORT" -U "$APP_DB_USER" -d "$psql_database" "$@"
}

# psql on the database $1 as the role the app logs in as. That role owns the
# tables, so code the app may have put behind one of them runs with the app's
# rights, never the superuser's.
as_app_psql() {
    if [ -n "${APP_DB_USER:-}" ]; then
        app_psql "$@"
    else
        run_psql "$@"
    fi
}

# Succeeds when a database named $1 exists.
database_exists() {
    found=$(admin_psql -At -v name="$1" <<'SQL'
SELECT count(*) FROM pg_database WHERE datname = :'name';
SQL
)
    [ "$found" = "1" ]
}

# Prints the client sessions connected to the database $1, one line each.
# Autovacuum workers are left out: they come and go on any database, and the
# rename ends them by itself.
sessions_on() {
    admin_psql -At -F ' | ' -v name="$1" <<'SQL'
SELECT pid, usename, coalesce(nullif(application_name, ''), '-'),
       coalesce(host(client_addr), 'local socket'), coalesce(state, '-')
FROM pg_stat_activity
WHERE datname = :'name' AND pid <> pg_backend_pid()
  AND backend_type = 'client backend'
ORDER BY backend_start;
SQL
}

# Ends the client sessions on the database $1, waiting up to 5 s for each.
terminate_sessions_on() {
    admin_psql -At -v name="$1" > /dev/null <<'SQL'
SELECT pg_terminate_backend(pid, 5000)
FROM pg_stat_activity
WHERE datname = :'name' AND pid <> pg_backend_pid()
  AND backend_type = 'client backend';
SQL
}

# A new, empty database with the live one's encoding, collation and owner
# (the server's defaults when there is no live database). template0, because
# the dump expects nothing beyond what a bare database holds.
create_restore_database() {
    admin_psql -v live="$DB_NAME" -v restore="$RESTORE_DB" <<'SQL'
SELECT count(*) > 0 AS found,
       max(pg_encoding_to_char(encoding)) AS encoding,
       max(datcollate::text) AS collate,
       max(datctype::text) AS ctype,
       max(pg_get_userbyid(datdba)::text) AS owner
FROM pg_database
WHERE datname = :'live' \gset live_
\if :live_found
CREATE DATABASE :"restore" WITH TEMPLATE template0 OWNER :"live_owner"
    ENCODING :'live_encoding' LC_COLLATE :'live_collate' LC_CTYPE :'live_ctype';
\else
CREATE DATABASE :"restore" WITH TEMPLATE template0;
\endif
SQL
}

# FORCE ends the sessions on it first: a leftover or half-restored copy has
# none worth keeping.
drop_restore_database() {
    admin_psql -v name="$RESTORE_DB" <<'SQL'
DROP DATABASE IF EXISTS :"name" WITH (FORCE);
SQL
}

# Fails, with the numbers, when the disk lacks room for the dump of $1 KiB
# uncompressed: once for staging it, and for the copy, which grows to about
# the live database's size, with the dump's size again on top for the indexes
# and the WAL the load writes. Checked before the dump is unpacked, so a dump
# too big for the disk never fills it. BACKUP_DIR's filesystem stands in for
# the database volume's and the container's own, which it usually shares; a
# size it cannot measure only warns. A disk that fills can stop the live
# Postgres on it too.
restore_space_ok() {
    live_kb=0
    if database_exists "$DB_NAME"; then
        live_kb=$(admin_psql -At -v name="$DB_NAME" <<'SQL'
SELECT pg_database_size(:'name') / 1024;
SQL
) || live_kb=""
    fi
    dump_kb="$1"
    free_kb=$(df -Pk "$BACKUP_DIR" 2>/dev/null | awk 'NR == 2 { print $4 }')
    # A malformed operand in the arithmetic below would end the script.
    for kb in "$live_kb" "$dump_kb" "$free_kb"; do
        case "$kb" in
            '' | *[!0-9]*)
                echo "[$(date)] WARN: cannot measure the room for ${RESTORE_DB}; restoring unchecked" >&2
                return 0
                ;;
        esac
    done
    needed_kb=$((live_kb + 2 * dump_kb))
    if [ "$free_kb" -lt "$needed_kb" ]; then
        if [ "${ALLOW_LOW_DISK:-0}" = "1" ]; then
            echo "[$(date)] WARN: ${free_kb} KiB free on the disk of ${BACKUP_DIR}, ${needed_kb} KiB wanted;" >&2
            echo "  restoring anyway (ALLOW_LOW_DISK=1)" >&2
            return 0
        fi
        echo "[$(date)] ERROR: ${free_kb} KiB free on the disk of ${BACKUP_DIR}; ${RESTORE_DB} needs about" >&2
        echo "  ${needed_kb} KiB (${DB_NAME} ${live_kb} KiB, the dump ${dump_kb} KiB unpacked, counted twice)." >&2
        echo "  Nothing restored; ${DB_NAME} is unchanged. When the database or the container's" >&2
        echo "  temp directory lives on another disk, -e ALLOW_LOW_DISK=1 goes ahead." >&2
        return 1
    fi
}

# Prints the number of tables the database $1 holds outside the system schemas.
table_count() {
    run_psql "$1" -At <<'SQL'
SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p')
  AND n.nspname NOT IN ('information_schema', 'pg_catalog', 'pg_toast');
SQL
}

# Prints, per schema of the database $1, its table count, a few row counts
# (empty where the schema has no such table) and its newest migration. It
# writes nothing but the session's own temporary functions.
summarize() {
    run_psql "$1" -P footer=off <<'SQL'
CREATE FUNCTION pg_temp.row_count(schema_name name, table_name text) RETURNS bigint
LANGUAGE plpgsql AS $$
DECLARE
    total bigint;
BEGIN
    -- Plain tables only, locked before the check so they stay so: reading a
    -- view put under the name would run the app's code.
    IF to_regclass(format('%I.%I', schema_name, table_name)) IS NULL THEN
        RETURN NULL;
    END IF;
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
CREATE FUNCTION pg_temp.newest_migration(schema_name name) RETURNS text
LANGUAGE plpgsql AS $$
DECLARE
    applied text;
BEGIN
    IF to_regclass(format('%I.django_migrations', schema_name)) IS NULL THEN
        RETURN NULL;
    END IF;
    EXECUTE format('LOCK TABLE %I.django_migrations IN ACCESS SHARE MODE', schema_name);
    IF NOT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = schema_name AND c.relname = 'django_migrations'
          AND c.relkind IN ('r', 'p')
    ) THEN
        RETURN NULL;
    END IF;
    EXECUTE format(
        'SELECT to_char(max(applied), ''YYYY-MM-DD HH24:MI'') FROM %I.django_migrations',
        schema_name
    ) INTO applied;
    RETURN applied;
EXCEPTION WHEN undefined_table OR invalid_schema_name THEN
    RETURN NULL;
END
$$;
SELECT n.nspname AS schema,
       (SELECT count(*) FROM pg_class c
        WHERE c.relnamespace = n.oid AND c.relkind IN ('r', 'p')) AS tables,
       pg_temp.row_count(n.nspname, 'tenants_tenant') AS tenants,
       pg_temp.row_count(n.nspname, 'accounts_jasminuser') AS logins,
       pg_temp.row_count(n.nspname, 'commissioning_member') AS members,
       pg_temp.row_count(n.nspname, 'commissioning_subscription') AS subscriptions,
       pg_temp.row_count(n.nspname, 'gdpr_deletionlog') AS erasures,
       pg_temp.newest_migration(n.nspname) AS newest_migration
FROM pg_namespace n
WHERE n.nspname NOT IN ('information_schema', 'pg_catalog', 'pg_toast')
  AND n.nspname !~ '^pg_(temp|toast_temp)_'
ORDER BY n.nspname <> 'public', n.nspname;
SQL
}

# Prints the live database's own grants and settings. pg_dump leaves these
# out (they come only with --create), so the restored database has the
# server's defaults instead.
database_level_settings() {
    admin_psql -At -v name="$DB_NAME" <<'SQL'
SELECT 'grants: ' || datacl::text
FROM pg_database
WHERE datname = :'name' AND datacl IS NOT NULL
UNION ALL
SELECT 'settings' || coalesce(' for ' || r.rolname, '') || ': '
       || array_to_string(s.setconfig, ', ')
FROM pg_db_role_setting s
JOIN pg_database d ON d.oid = s.setdatabase
LEFT JOIN pg_roles r ON r.oid = s.setrole
WHERE d.datname = :'name';
SQL
}

# Both renames in one transaction: either the restored copy is <db> and the
# old database is REPLACED_DB, or nothing changed. With $1 = 1 the copy gets
# its mark in the same transaction, so it never is <db> without it.
swap_databases() {
    admin_psql -v live="$DB_NAME" -v restore="$RESTORE_DB" -v replaced="$REPLACED_DB" \
        -v mark="$REPLAY_PENDING_MARK" -v marked="$1" <<'SQL'
SELECT count(*) > 0 AS live_found FROM pg_database WHERE datname = :'live' \gset
BEGIN;
\if :marked
COMMENT ON DATABASE :"restore" IS :'mark';
\endif
\if :live_found
ALTER DATABASE :"live" RENAME TO :"replaced";
\endif
ALTER DATABASE :"restore" RENAME TO :"live";
COMMIT;
SQL
}

# Prints a line for every exported billing run and every finalized invoice and
# delivery note of the database $1, all farms. No person's name: the output
# stays in a terminal's scrollback. The timeout keeps a slow query from holding
# up the instructions printed after it.
sent_out() {
    (
        export PGOPTIONS="${PGOPTIONS} -c statement_timeout=60s"
        as_app_psql "$1" -At <<'SQL'
SELECT format(source.query, n.nspname, n.nspname)
FROM (VALUES
    ('payments_billingrun', $q$
        SELECT concat(%L, ': billing run, created ',
            to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI'), ' UTC, collection date ',
            collection_date, ', ', payment_method, ', ', charge_count, ' charges, ',
            total_amount, ' EUR (', id, ')')
        FROM %I.payments_billingrun WHERE status <> 'DRAFT'$q$),
    ('commissioning_invoicereseller', $q$
        SELECT concat(%L, ': ', replace(document_type, 'storno', 'cancellation'), ', finalized ',
            to_char(finalized_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI'), ' UTC: ',
            concat_ws('-', nullif(prefix, ''), number), ' of ', date)
        FROM %I.commissioning_invoicereseller WHERE is_finalized$q$),
    ('commissioning_deliverynotereseller', $q$
        SELECT concat(%L, ': delivery note, finalized ',
            to_char(finalized_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI'), ' UTC: ',
            concat_ws('-', nullif(prefix, ''), number), ' of ', date)
        FROM %I.commissioning_deliverynotereseller WHERE is_finalized$q$)
) AS source (table_name, query)
JOIN pg_class c ON c.relname = source.table_name AND c.relkind = 'r'
JOIN pg_namespace n ON n.oid = c.relnamespace
ORDER BY n.nspname, source.table_name
\gexec
SQL
    )
}

# Prints what the replaced database sent out and the restored one doesn't
# know. A comparison, not a time: a run created before the backup and exported
# after it is a draft again too, and no column says when it was exported.
undone_by_the_restore() {
    sent_out "$DB_NAME" > "${WORK_DIR}/restored" || return 1
    sent_out "$REPLACED_DB" > "${WORK_DIR}/replaced" || return 1
    sort -o "${WORK_DIR}/restored" "${WORK_DIR}/restored" || return 1
    sort -o "${WORK_DIR}/replaced" "${WORK_DIR}/replaced" || return 1
    comm -13 "${WORK_DIR}/restored" "${WORK_DIR}/replaced" > "${WORK_DIR}/undone" || return 1
    # Without the control characters a stored value could send to the terminal.
    tr -d '\000-\010\013-\037\177' < "${WORK_DIR}/undone" | sed 's/^/    /'
}

# ── GDPR deletion ledger ───────────────────────────────────────
# Capture the erasures made since the last ledger run while the live database
# still has them. A database too broken to read leaves the ledger as it was,
# and a tenant whose log can't be read adds nothing. The swap refreshes it
# once more.
# backup.sh ledger --strict exits 0 for a full refresh and 3 when it merged
# every tenant but those it couldn't read, which it names; the swap holds the
# second refresh to what the first one reached.
# Sets refresh_status and refresh_skipped (those schemas, one per line).
refresh_ledger() {
    refresh_skipped=""
    refresh_status=0
    if skipped_file=$(mktemp "${TMPDIR:-/tmp}/ledger-skipped.XXXXXX"); then
        LEDGER_SKIPPED_FILE="$skipped_file" /usr/local/bin/backup.sh ledger --strict \
            || refresh_status=$?
        refresh_skipped=$(cat "$skipped_file" 2>/dev/null || true)
        rm -f "$skipped_file"
    else
        # Merged all the same; only a tenant it skips goes unnamed.
        echo "[$(date)] WARN: cannot create a file for the ledger refresh to name skipped tenants in" >&2
        /usr/local/bin/backup.sh ledger --strict || refresh_status=$?
    fi
    # A 3 that names no tenant can't be compared with the other refresh.
    if [ "$refresh_status" = "3" ] && [ -z "$refresh_skipped" ]; then
        refresh_status=1
    fi
}

# The backup.sh of an image older than this script (after rollback.sh, step
# 0) reads past a tenant it can't read and says nothing about it, so the
# swap can't tell such a tenant from one it read.
if ! grep -q LEDGER_SKIPPED_FILE /usr/local/bin/backup.sh; then
    echo "[$(date)] WARN: this image's backup.sh doesn't name the tenants it can't read: a tenant" >&2
    echo "  whose deletion log can't be read before the swap goes unnoticed, and the erasures" >&2
    echo "  it made since the first refresh stay only in the database the swap replaces." >&2
fi

echo "[$(date)] Refreshing the GDPR deletion ledger from the live database..."
refresh_ledger
ledger_status=$refresh_status
first_skipped=$refresh_skipped
case "$ledger_status" in
    0) ledger_refreshed=full ;;
    3)
        ledger_refreshed=partial
        echo "[$(date)] WARN: a tenant's deletion log could not be read (above); the ledger holds the rest" >&2
        ;;
    *)
        ledger_refreshed=none
        echo "[$(date)] WARN: could not refresh the ledger (above); using what it holds" >&2
        ;;
esac

if [ ! -f "$LEDGER_FILE" ] && [ "${ALLOW_MISSING_GDPR_LEDGER:-0}" != "1" ]; then
    echo "[$(date)] ERROR: ${LEDGER_FILE} is missing. Without it, erasures made after" >&2
    echo "  this backup can't be re-applied. Restore it from the off-host copy (see the" >&2
    echo "  header of this script). When that copy can't be read, this says how to write" >&2
    echo "  one from the live database while it still runs, without the erasures only" >&2
    echo "  the copy holds:" >&2
    echo "    docker compose exec backup /usr/local/bin/backup.sh ledger --strict" >&2
    echo "  Or set ALLOW_MISSING_GDPR_LEDGER=1 if this deployment has never erased anyone." >&2
    exit 1
fi
if [ -f "$LEDGER_FILE" ]; then
    echo "[$(date)] GDPR deletion ledger: $(wc -l < "$LEDGER_FILE") entries"
fi

# Warned about now, not only at the swap: the restore before it can take a
# while.
early_sessions=$(sessions_on "$DB_NAME" 2>/dev/null || true)
if [ -n "$early_sessions" ]; then
    echo "[$(date)] WARN: sessions are connected to ${DB_NAME}. Stop backend and huey before" >&2
    echo "  the swap (docker compose stop backend huey); the swap refuses while sessions are" >&2
    echo "  connected:" >&2
    echo "$early_sessions" | sed 's/^/    /' >&2
fi

# ── Restore into a new database ────────────────────────────────
echo "[$(date)] Decrypting ${BACKUP_FILE}..."

# Not one pipe gpg | gunzip | psql: the dump is staged so its completion
# trailer is checked before anything is created, and each step runs as its
# own command so ``set -e`` catches a failure where it happens; psql aborts on
# the first SQL error (``ON_ERROR_STOP=1``).
# The plaintext goes into a directory only the user running this can read, in
# the container's own filesystem: not the shared /backups, which holds
# ciphertext only, and not a tmpfs, which would count against the container's
# memory limit. The exit trap removes it. A run killed outright (SIGKILL: a
# stop timeout, the OOM killer) skips every trap, so a later run removes what
# such a run left, once it is a day old and so no longer in use; a one-off
# container takes it along.
WORK_PARENT="${TMPDIR:-/tmp}"
find "$WORK_PARENT" -mindepth 1 -maxdepth 1 -type d -name 'restore.*' \
    -mmin +1440 -exec rm -rf {} \; 2>/dev/null || true
WORK_DIR=$(umask 077 && mktemp -d "${WORK_PARENT}/restore.XXXXXX")
TMP_GZ="${WORK_DIR}/dump.sql.gz"
TMP_SQL="${WORK_DIR}/dump.sql"
# "restoring" from the creation of RESTORE_DB until the dump is in: the
# script ending in that state, by an error or a signal, drops the copy.
RESTORE_STATE=""
cleanup() {
    rm -rf "$WORK_DIR"
    if [ "$RESTORE_STATE" = "restoring" ]; then
        echo "[$(date)] ERROR: the restore into ${RESTORE_DB} did not finish; dropping it." >&2
        echo "  ${DB_NAME} is unchanged." >&2
        drop_restore_database \
            || echo "[$(date)] WARN: could not drop ${RESTORE_DB}; the next run drops it" >&2
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

printf '%s\n' "$BACKUP_ENCRYPTION_KEY" \
    | gpg --batch --yes --quiet --decrypt --passphrase-fd 0 \
        --output "$TMP_GZ" "$BACKUP_FILE"

# A copy an earlier run left is never reused, and dropping it first frees its
# room for the check below.
if database_exists "$RESTORE_DB"; then
    echo "[$(date)] Dropping ${RESTORE_DB}, left over from an earlier restore..."
    drop_restore_database
fi

# The unpacked size, counted from a stream rather than written to disk: gzip's
# own record of it (gzip -l) wraps past 4 GiB.
restore_space_ok "$(( $(gunzip -c "$TMP_GZ" | wc -c) / 1024 ))"

gunzip -c "$TMP_GZ" > "$TMP_SQL"
rm -f "$TMP_GZ"

# The completion trailer pg_dump writes last, which backup.sh checks every
# dump for: a file without it, cut short or no dump at all, would restore
# into a database missing whatever it lacks, and the swap would put that in
# place of the live one.
if ! tail -n 5 "$TMP_SQL" | grep -q 'PostgreSQL database dump complete'; then
    echo "[$(date)] ERROR: $(basename "$BACKUP_FILE") does not end like a complete pg_dump;" >&2
    echo "  nothing restored. ${DB_NAME} is unchanged." >&2
    exit 1
fi

# A dump made with --create drops and creates its database and connects to
# it: loaded here, it would drop the live database by name, and the copy
# would stay empty.
if grep -Eq '^(DROP DATABASE|CREATE DATABASE|\\connect)' "$TMP_SQL"; then
    echo "[$(date)] ERROR: $(basename "$BACKUP_FILE") drops, creates or connects to whole databases" >&2
    echo "  (pg_dump --create or pg_dumpall), which backup.sh never writes; nothing restored." >&2
    echo "  ${DB_NAME} is unchanged." >&2
    exit 1
fi

echo "[$(date)] Restoring into the new database ${RESTORE_DB}..."
create_restore_database
RESTORE_STATE="restoring"
# Not --single-transaction: a new database needs no rollback, since a failed
# restore drops it, and one transaction would hold a lock on every restored
# relation until the end, thousands per tenant schema, past what Postgres'
# default lock table holds. The query results the dump prints (setval and
# the like) go to /dev/null; errors still reach stderr.
if [ -n "${APP_DB_USER:-}" ]; then
    # The app's role loads the dump, which names no owners, so the role owns
    # the copy. Loaded as the superuser, the dump's constraints and indexes
    # would run functions of the app's with the superuser's rights. The script
    # creates the role if it is missing and hands it the new, empty database.
    PGHOST="$DB_HOST" PGPORT="$DB_PORT" sh /usr/local/bin/app_db_role.sh "$RESTORE_DB"
    app_psql "$RESTORE_DB" -f "$TMP_SQL" > /dev/null
else
    run_psql "$RESTORE_DB" -f "$TMP_SQL" > /dev/null
fi
rm -f "$TMP_SQL"
RESTORE_STATE="restored"
echo "[$(date)] The dump is restored into ${RESTORE_DB}."

# ── Check, confirm, swap ───────────────────────────────────────
# A dump with no table in it loads without an error, and the swap would put an
# empty database in place of the live one.
restored_tables=$(table_count "$RESTORE_DB") || restored_tables=""
case "$restored_tables" in
    '' | 0)
        echo "[$(date)] ERROR: ${RESTORE_DB} holds no tables, or can't be read; not swapping." >&2
        echo "  ${DB_NAME} is unchanged, and ${RESTORE_DB} stays for a look until the next run drops it." >&2
        exit 1
        ;;
esac
echo ""
echo "Restored copy, ${RESTORE_DB}, from $(basename "$BACKUP_FILE"):"
if ! summarize "$RESTORE_DB"; then
    echo "[$(date)] ERROR: cannot read the restored copy; not swapping. ${DB_NAME} is" >&2
    echo "  unchanged, and ${RESTORE_DB} stays for a look until the next run drops it." >&2
    exit 1
fi
live_found=0
if database_exists "$DB_NAME"; then
    live_found=1
    echo "Live database, ${DB_NAME}, which the swap replaces:"
    summarize "$DB_NAME" || echo "  (cannot read ${DB_NAME})"
    own_settings=$(database_level_settings || true)
    if [ -n "$own_settings" ]; then
        echo "NOTE: ${DB_NAME} has grants or settings of its own, which a dump doesn't"
        echo "  carry; the restored database starts with the server's defaults. Re-apply"
        echo "  any that still matter after the swap:"
        echo "$own_settings" | sed 's/^/    /'
        echo ""
    fi
else
    echo "There is no database ${DB_NAME}: the swap only renames ${RESTORE_DB}."
    echo ""
fi

# The app holds a connection only while a request or a task runs, so the
# session check below cannot tell an idle app from a stopped one.
echo "Backend and huey have to be stopped before the swap:"
echo "      docker compose stop backend huey"
echo "  An app still running when the names swap opens the restored copy on its next"
echo "  request and serves the personal data erased since the backup."
answer=""
if [ "${CONFIRM_SWAP:-0}" = "1" ]; then
    answer="swap"
elif [ -t 0 ]; then
    printf 'Type "swap" once backend and huey are stopped, to make %s the database %s: ' \
        "$RESTORE_DB" "$DB_NAME"
    read -r answer || answer=""
fi
if [ "$answer" != "swap" ]; then
    echo "[$(date)] Not swapped: ${DB_NAME} is unchanged."
    echo "  ${RESTORE_DB} holds the restored copy, with the personal data erased since"
    echo "  the backup. Drop it once done with it:"
    echo "      docker compose exec postgres dropdb -U ${DB_USER} ${RESTORE_DB}"
    echo "  To put a restore in place, stop backend and huey, run this script again and"
    echo "  type \"swap\", or pass -e CONFIRM_SWAP=1."
    exit 0
fi

if [ "$live_found" = "1" ]; then
    # The ledger cron and this script's own checks connect for a moment, so
    # give the sessions a few seconds to end before refusing.
    sessions=$(sessions_on "$DB_NAME")
    waited=0
    while [ -n "$sessions" ] && [ "$waited" -lt 10 ]; do
        sleep 1
        waited=$((waited + 1))
        sessions=$(sessions_on "$DB_NAME")
    done
    if [ -n "$sessions" ]; then
        if [ "${TERMINATE_SESSIONS:-0}" != "1" ]; then
            echo "[$(date)] ERROR: these sessions are connected to ${DB_NAME}; not swapping:" >&2
            echo "$sessions" | sed 's/^/    /' >&2
            echo "  Stop backend and huey if they still run (docker compose stop backend huey)" >&2
            echo "  and run the restore again. Once the app is stopped, -e TERMINATE_SESSIONS=1" >&2
            echo "  ends the sessions left, such as a psql shell or the nightly pg_dump." >&2
            echo "  ${DB_NAME} is unchanged, and ${RESTORE_DB} keeps the restored copy until the" >&2
            echo "  next run drops it." >&2
            exit 1
        fi
        echo "[$(date)] Ending the sessions connected to ${DB_NAME}:"
        echo "$sessions" | sed 's/^/    /'
        terminate_sessions_on "$DB_NAME"
    fi
    # An app still running holds a session only while a request or a task
    # runs, so a single look sees it by chance at best, and the sessions
    # ended above come back with its next one. Watch for five seconds more,
    # looking five times a second, and refuse once a session turns up.
    looks=0
    while [ "$looks" -lt 25 ]; do
        sleep 0.2
        looks=$((looks + 1))
        sessions=$(sessions_on "$DB_NAME")
        if [ -n "$sessions" ]; then
            echo "[$(date)] ERROR: sessions keep connecting to ${DB_NAME}; not swapping:" >&2
            echo "$sessions" | sed 's/^/    /' >&2
            echo "  Something still runs against it. Stop it (docker compose stop backend huey," >&2
            echo "  if the app still runs) and run the restore again. ${DB_NAME} is unchanged," >&2
            echo "  and ${RESTORE_DB} keeps the restored copy until the next run drops it." >&2
            exit 1
        fi
    done

    # Erasures made since the refresh at the start are in the live database
    # only, and once the names swap the ledger is read from the restored
    # copy. With nothing connected any more, this refresh catches them all.
    # It has to reach at least what the first refresh reached: only what the
    # live database didn't let either of them read goes ahead without it.
    echo "[$(date)] Refreshing the GDPR deletion ledger once more before the swap..."
    refresh_ledger
    swap_ledger_status=$refresh_status
    # Tenants this refresh skipped that the first one read.
    newly_skipped=""
    while read -r schema; do
        [ -n "$schema" ] || continue
        case "
${first_skipped}
" in
            *"
${schema}
"*) ;;
            *) newly_skipped="${newly_skipped} ${schema}" ;;
        esac
    done <<EOF
$refresh_skipped
EOF
    if [ "$swap_ledger_status" != "0" ]; then
        if [ "$ledger_refreshed" = "full" ] \
                || { [ "$ledger_refreshed" = "partial" ] \
                    && { [ "$swap_ledger_status" != "3" ] || [ -n "$newly_skipped" ]; }; }; then
            if [ -n "$newly_skipped" ]; then
                echo "[$(date)] ERROR: the deletion log of${newly_skipped} could be read at the start and no longer can" >&2
            fi
            echo "[$(date)] ERROR: could not refresh the GDPR deletion ledger as far as at the start" >&2
            echo "  (above); not swapping. The erasures it could not read since then would be lost" >&2
            echo "  with the swap. ${DB_NAME} is unchanged, and ${RESTORE_DB} keeps the restored" >&2
            echo "  copy until the next run drops it. Fix what the errors above name and run the" >&2
            echo "  restore again. A tenant whose log still can't be read then no longer stops it:" >&2
            echo "  that run swaps with a warning, and the erasures the ledger misses stay only in" >&2
            echo "  the database it replaces." >&2
            exit 1
        fi
        echo "[$(date)] WARN: could not refresh the GDPR deletion ledger in full before the swap either;" >&2
        echo "  for what it could not read it holds the erasures up to its last successful run," >&2
        echo "  and later ones stay only in ${REPLACED_DB}" >&2
    fi
fi

# With a ledger there are erasures to replay, and the app stays off the copy
# until they are. Without one (ALLOW_MISSING_GDPR_LEDGER=1) nothing is replayed.
replay_pending=0
if [ -f "$LEDGER_FILE" ]; then
    replay_pending=1
fi

if [ "$live_found" = "1" ]; then
    echo "[$(date)] Swapping: ${DB_NAME} -> ${REPLACED_DB}, ${RESTORE_DB} -> ${DB_NAME}"
else
    echo "[$(date)] Renaming ${RESTORE_DB} to ${DB_NAME}"
fi
if ! swap_databases "$replay_pending"; then
    echo "[$(date)] ERROR: the swap failed and changed nothing: ${DB_NAME} is as it was," >&2
    echo "  and ${RESTORE_DB} keeps the restored copy until the next run drops it." >&2
    exit 1
fi

echo "[$(date)] Database restored: ${DB_NAME} now holds $(basename "$BACKUP_FILE")."
undone=""
undone_known=0
if [ "$live_found" = "1" ]; then
    if undone=$(undone_by_the_restore); then
        undone_known=1
    fi
    replaced_size=$(admin_psql -At -v name="$REPLACED_DB" <<'SQL'
SELECT pg_size_pretty(pg_database_size(:'name'));
SQL
) || replaced_size="size unknown"
    echo "[$(date)] The database it replaced is kept as ${REPLACED_DB} (${replaced_size})."
fi
echo ""
echo "============================================================"
echo " ACTION REQUIRED — re-apply the GDPR erasures, THEN start"
echo "============================================================"
echo " This was a SQL-only restore. Personal data that was lawfully"
echo " erased AFTER this backup was taken has just been"
echo " re-materialised. If the media volume needs restoring too, do"
echo " that first (step 3 in the header of backups/restore.sh). Then,"
echo " with backend and huey still stopped, run from the repo root"
echo " (migrates first, then replays the ledger):"
echo ""
echo "     docker compose run --rm --no-deps -T -e SKIP_MIGRATIONS=0 \\"
echo "         huey manage replay_gdpr_deletions --ledger ${LEDGER_FILE}"
echo ""
echo " Then check that FIELD_ENCRYPTION_KEY in .env opens the restored data:"
echo ""
echo "     docker compose run --rm --no-deps -T --entrypoint python huey \\"
echo "         manage.py shell < scripts/check_encrypted_values.py"
echo ""
echo " If it names unreadable values, the backup is older than a key rotation:"
echo " step 5 in the header of backups/restore.sh says what to do."
echo ""
echo " What was entered after the backup is gone from the app, while what"
echo " it sent out stands. Tell every farm before the app starts again:"
echo "  - Direct debits sent to the bank since count as not collected, and"
echo "    the next billing run would debit those members again. Export each"
echo "    such run again and do NOT upload its file. Where the run is"
echo "    missing, or its collection date has passed (delete it then),"
echo "    create it first, with a collection date from today on."
echo "  - Invoices and delivery notes finalized since are missing or drafts"
echo "    again, and their numbers are given out again. Enter the missing"
echo "    ones and finalize them again in the order of their numbers,"
echo "    before any new one."
echo "  - Invoices and cooperative shares marked paid since are unpaid"
echo "    again, and mail sent since is missing from the email log."
echo "  - Registrations, orders and every other entry since are lost."
if [ "$undone_known" = "1" ] && [ -n "$undone" ]; then
    echo ""
    echo " These are the runs and documents concerned, by farm:"
    echo ""
    printf '%s\n' "$undone"
    echo ""
elif [ "$undone_known" = "1" ]; then
    echo " No exported billing run and no finalized invoice or delivery note"
    echo " in the replaced database is missing from the restored one."
elif [ "$live_found" = "1" ]; then
    echo " The runs and documents concerned could not be read from"
    echo " ${REPLACED_DB} (above)."
fi
if [ "$undone_known" = "1" ]; then
    echo " If the replaced database had lost data itself, this leaves out what"
    echo " was lost: go by the files below."
fi
echo " The files written since the backup show what went out. Unless the"
echo " media volume was lost too, it still has them, one directory per farm"
echo " (billing_runs, invoicesresellers, deliverynotesresellers):"
echo ""
echo "     docker compose exec backup find /app/media -type f -newer ${BACKUP_FILE}"
echo ""
echo " The list leaves out files written while the backup ran, and proves"
echo " nothing if the backup file was copied here since. To go by the time"
echo " in its name (UTC), when the backup started, replace -newer <file>"
echo " with -mmin -<minutes from that time until now>."
echo ""
echo " Only then start the app again:"
echo ""
echo "     docker compose up -d backend huey"
echo "     docker compose restart gateway"
echo ""
if [ "$replay_pending" = "1" ]; then
    echo " Until that run has finished, backend and huey refuse to start on"
    echo " this database; a --dry-run doesn't count."
else
    echo " Starting it first serves the re-materialised personal data."
fi
if [ "$live_found" = "1" ]; then
    echo ""
    echo " The database as it was before the restore is kept, a full"
    echo " copy on the same disk that no erasure from now on reaches."
    echo " Drop it once the restored data has proven good:"
    echo ""
    echo "     docker compose exec postgres dropdb -U ${DB_USER} ${REPLACED_DB}"
    echo ""
    echo " To go back to it instead: stop backend and huey, refresh the"
    echo " ledger with the erasures made on the restored data, swap the"
    echo " names back (one transaction, which also marks the database"
    echo " brought back, so the app stays off it until the replay ran; the"
    echo " restored copy is kept under a name no restore drops), and then,"
    echo " before starting the app, run the replay above again:"
    echo ""
    echo "     docker compose stop backend huey"
    echo "     docker compose exec backup /usr/local/bin/backup.sh ledger --strict"
    echo ""
    echo " Exit 3 means a tenant's log couldn't be read (named above) and the"
    echo " rest is merged: swap back only once you know what it erased."
    echo " Any other failure merged nothing; fix it first."
    echo ""
    echo "     docker compose exec -e PGOPTIONS='-c search_path=pg_catalog' postgres \\"
    echo "       psql -U ${DB_USER} -d ${ADMIN_DB} -c \\"
    echo "       'COMMENT ON DATABASE \"${REPLACED_DB}\" IS \$\$${REPLAY_PENDING_MARK}\$\$; ALTER DATABASE \"${DB_NAME}\" RENAME TO \"${SWAPPED_BACK_DB}\"; ALTER DATABASE \"${REPLACED_DB}\" RENAME TO \"${DB_NAME}\"'"
fi
echo "============================================================"
