"""``backups/restore.sh`` never replays a dump over the live database.

The dumps carry ``--clean`` DROP statements without CASCADE, which fail on
whatever was added since the dump was taken: a table in a tenant schema, a
foreign key into a dumped table, a new tenant's schema. So the script restores
into a new database, ``<db>_restore``, drops it again when the restore fails,
and only on an explicit confirmation swaps the names, both renames in one
transaction, keeping the replaced database. It refuses the swap while client
sessions are connected to the live database or keep connecting to it, and
refreshes the GDPR deletion ledger once more right before it. With a ledger to
replay, the swap marks the copy it puts in place, and backend and huey stay off
it until the replay has run. It runs one at a time and refuses a dump that
creates its own database, a copy the disk has no room for and a copy without
tables.

These tests run a copy of the script under ``sh`` with psql, gpg and sleep
stubbed on the PATH and backup.sh replaced by a stub. The psql stub records
every call and plays the server's side on a list of database names and a list
of sessions. The restore against a real Postgres, over a migrated copy too, is
what ``scripts/restore_drill.sh`` runs.
"""

from __future__ import annotations

import gzip
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
DJANGO_CORE = Path(__file__).resolve().parents[3]
RESTORE_SH = REPO_ROOT / "backups" / "restore.sh"
RESTORE_DRILL_SH = REPO_ROOT / "scripts" / "restore_drill.sh"
# Where the backup image installs backup.sh, which restore.sh runs for the
# ledger refreshes. The copy under test runs the stub instead.
BACKUP_SH_IN_IMAGE = "/usr/local/bin/backup.sh"

# Writes each call to $PSQL_STUB/calls/NNN — the database, the file, the -v
# variables, then the SQL from stdin — and answers for the server from
# $PSQL_STUB/databases (one name per line), $PSQL_STUB/sessions (one
# "<backend_type>|<row>" line per session on the live database), tables (the
# restored copy's table count, 4 without it), the flag
# files replay_fails and sessions_come_back, and session_pattern: with it the
# sessions belong to an app that connects only now and then, and the n-th
# session check sees them where the pattern's n-th character is "+" (the
# last character repeats).
_PSQL = r"""#!/bin/sh
stub="$PSQL_STUB"
databases="$stub/databases"
sessions="$stub/sessions"
db="" file="" vars="" prev=""
for arg; do
    case "$prev" in
        -d) db="$arg" ;;
        -f) file="$arg" ;;
        -v) vars="$vars $arg" ;;
    esac
    prev="$arg"
done
var() {
    for pair in $vars; do
        case "$pair" in "$1="*) echo "${pair#*=}"; return ;; esac
    done
}
has() { grep -qx "$1" "$databases"; }
without() { grep -vx "$1" "$databases" > "$databases.new"; mv "$databases.new" "$databases"; }
seen() {
    [ -f "$stub/session_pattern" ] || return 0
    checks=$(( $(cat "$stub/checks" 2>/dev/null || echo 0) + 1 ))
    echo "$checks" > "$stub/checks"
    pattern=$(cat "$stub/session_pattern")
    mark=$(printf '%s' "$pattern" | cut -c"$checks")
    [ -n "$mark" ] || mark=$(printf '%s' "$pattern" | tail -c 1)
    [ "$mark" = "+" ]
}

sql=""
if [ -z "$file" ]; then
    sql=$(cat)
fi
count=$(ls "$stub/calls" | wc -l | tr -d ' ')
{
    echo "db=$db"
    echo "file=$file"
    echo "args=$*"
    printf '%s\n' "$sql"
} > "$stub/calls/$(printf '%03d' $((count + 1)))"

if [ -n "$file" ]; then
    if [ -f "$stub/replay_fails" ]; then
        echo "psql:$file:42: ERROR:  cannot drop constraint" >&2
        exit 3
    fi
    exit 0
fi
case "$sql" in
    *"payments_billingrun"*)
        # What each database sent out: the files sent_out_restored and
        # sent_out_replaced, none without them; sent_out_fails fails the query.
        [ ! -f "$stub/sent_out_fails" ] || exit 3
        case "$db" in
            *_pre_restore_*) cat "$stub/sent_out_replaced" 2>/dev/null ;;
            *) cat "$stub/sent_out_restored" 2>/dev/null ;;
        esac
        ;;
    *"ALTER DATABASE"*)
        # As in Postgres: the rename ends autovacuum workers itself, and any
        # other session refuses it. An app between two requests holds none.
        if [ -f "$sessions" ] && [ ! -f "$stub/session_pattern" ] \
                && grep -qv "^autovacuum worker|" "$sessions"; then
            echo "ERROR:  database \"$(var live)\" is being accessed by other users" >&2
            exit 3
        fi
        rm -f "$sessions"
        if has "$(var live)"; then
            without "$(var live)"
            echo "$(var replaced)" >> "$databases"
        fi
        without "$(var restore)"
        echo "$(var live)" >> "$databases"
        ;;
    *"CREATE DATABASE"*) echo "$(var restore)" >> "$databases" ;;
    *"DROP DATABASE"*) without "$(var name)" ;;
    *"pg_terminate_backend"*)
        if [ -f "$sessions" ] && [ ! -f "$stub/sessions_come_back" ]; then
            case "$sql" in
                *"backend_type = 'client backend'"*)
                    grep -v "^client backend|" "$sessions" > "$sessions.new" ;;
                *) : > "$sessions.new" ;;
            esac
            mv "$sessions.new" "$sessions"
        fi
        ;;
    *"FROM pg_stat_activity"*)
        if [ -f "$sessions" ] && seen; then
            case "$sql" in
                *"backend_type = 'client backend'"*)
                    grep "^client backend|" "$sessions" | cut -d'|' -f2- ;;
                *) cut -d'|' -f2- "$sessions" ;;
            esac
        fi
        ;;
    *"pg_db_role_setting"*) ;;
    *"pg_size_pretty"*) echo "8 MB" ;;
    *"pg_database_size"*) echo 1024 ;;
    *"pg_temp.row_count"*) printf ' schema | tables\n public |      4\n' ;;
    *"count(*) FROM pg_class"*) cat "$stub/tables" 2>/dev/null || echo 4 ;;
    *"FROM pg_database WHERE datname"*)
        if has "$(var name)"; then echo 1; else echo 0; fi
        ;;
esac
exit 0
"""

# Records each run as a call ("backup.sh <args>" in place of the SQL) and
# fails the n-th one when $PSQL_STUB/refresh_fails_<n> exists.
_BACKUP_SH = r"""#!/bin/sh
stub="$PSQL_STUB"
count=$(ls "$stub/calls" | wc -l | tr -d ' ')
printf 'db=\nfile=\nargs=%s\nbackup.sh %s\n' "$*" "$*" \
    > "$stub/calls/$(printf '%03d' $((count + 1)))"
runs=$(( $(cat "$stub/refreshes" 2>/dev/null || echo 0) + 1 ))
echo "$runs" > "$stub/refreshes"
if [ -f "$stub/refresh_fails_$runs" ]; then
    echo "ERROR: GDPR ledger: cannot list tenant schemas" >&2
    exit 1
fi
if [ -f "$stub/refresh_partial_$runs" ]; then
    echo "ERROR: GDPR ledger: a tenant's log could not be read" >&2
    cat "$stub/refresh_partial_$runs" > "$LEDGER_SKIPPED_FILE"
    exit 3
fi
exit 0
"""

# Decrypts by copying the input file to --output, once the passphrase came in
# on stdin (--passphrase-fd 0). The passphrase among its arguments, where ps
# would show it, fails it.
_GPG = """#!/bin/sh
out="" prev="" last="" fd=""
for arg; do
    if [ "$arg" = "$BACKUP_ENCRYPTION_KEY" ]; then
        echo "gpg stub: the passphrase is on the command line" >&2
        exit 2
    fi
    if [ "$prev" = "--output" ]; then
        out="$arg"
    fi
    if [ "$prev" = "--passphrase-fd" ]; then
        fd="$arg"
    fi
    prev="$arg"
    last="$arg"
done
if [ "$fd" != "0" ] || ! read -r key || [ "$key" != "$BACKUP_ENCRYPTION_KEY" ]; then
    echo "gpg stub: no passphrase on stdin" >&2
    exit 2
fi
cp "$last" "$out"
"""

_SLEEP = "#!/bin/sh\nexit 0\n"

# Takes the lock unless $PSQL_STUB/locked says another run holds it.
_FLOCK = '#!/bin/sh\n[ ! -f "$PSQL_STUB/locked" ]\n'

# The restore's /backups. The dump sits in a directory of its own, which the
# tests check for files the script leaves next to it.
BACKUP_DIR_IN_IMAGE = 'BACKUP_DIR="/backups"'

# How pg_dump ends a plain dump: its completion trailer, then the \unrestrict
# line pg_dump 15.14 and later add.
DUMP_END = b"\n--\n-- PostgreSQL database dump complete\n--\n\n\\unrestrict key\n\n"

LIVE = "jasmin"
RESTORE = "jasmin_restore"
# The comment the swap puts on the restored copy while a ledger waits for its
# replay.
MARK = "jasmin:erasure-replay-pending"
SESSION = "4242 | jasmin | gunicorn | 172.18.0.5 | idle"
AUTOVACUUM = "266 |  | - | local socket | active"


@dataclass(frozen=True)
class Call:
    database: str
    file: str
    args: str
    sql: str

    @property
    def is_ledger_refresh(self) -> bool:
        return self.sql.startswith("backup.sh ledger")

    @property
    def is_session_check(self) -> bool:
        return "FROM pg_stat_activity" in self.sql and not self.is_termination

    @property
    def is_termination(self) -> bool:
        return "pg_terminate_backend" in self.sql

    @property
    def is_swap(self) -> bool:
        return "ALTER DATABASE" in self.sql


@dataclass
class Restore:
    dir: Path

    @property
    def stub(self) -> Path:
        return self.dir / "stub"

    @property
    def script(self) -> Path:
        return self.dir / "restore.sh"

    @property
    def dump(self) -> Path:
        return self.dir / "backups" / "jasmin_20261012_020000.sql.gz.gpg"

    @property
    def ledger(self) -> Path:
        return self.dir / "backup_dir" / "gdpr-deletion-ledger.jsonl"

    def databases(self) -> set[str]:
        return set((self.stub / "databases").read_text().split())

    def set_databases(self, *names: str) -> None:
        (self.stub / "databases").write_text("".join(f"{name}\n" for name in names))

    def connect_session(
        self, row: str = SESSION, backend_type: str = "client backend"
    ) -> None:
        with (self.stub / "sessions").open("a") as sessions:
            sessions.write(f"{backend_type}|{row}\n")

    def let_sessions_come_back(self) -> None:
        (self.stub / "sessions_come_back").touch()

    def connect_now_and_then(self, pattern: str) -> None:
        (self.stub / "session_pattern").write_text(pattern)

    def fail_the_replay(self) -> None:
        (self.stub / "replay_fails").touch()

    def fail_ledger_refresh(self, run: int) -> None:
        (self.stub / f"refresh_fails_{run}").touch()

    def skip_tenants_in_ledger_refresh(self, run: int, *schemas: str) -> None:
        """The refresh exits 3 and names ``schemas``, none when there are none."""
        (self.stub / f"refresh_partial_{run}").write_text(
            "".join(f"{schema}\n" for schema in schemas)
        )

    def send_out(self, *, replaced: tuple[str, ...], restored: tuple[str, ...]) -> None:
        """What each database holds as sent out, a line each."""
        for name, lines in (("replaced", replaced), ("restored", restored)):
            (self.stub / f"sent_out_{name}").write_text(
                "".join(f"{line}\n" for line in lines)
            )

    def fail_the_sent_out_query(self) -> None:
        (self.stub / "sent_out_fails").touch()

    def restore_no_tables(self) -> None:
        (self.stub / "tables").write_text("0\n")

    def hold_the_lock(self) -> None:
        (self.stub / "locked").touch()

    def leave_no_room(self, free_kb: int = 100) -> None:
        df = self.dir / "bin" / "df"
        df.write_text(
            "#!/bin/sh\n"
            "echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
            f"echo '/dev/sda1 100000 99900 {free_kb} 100% /'\n"
        )
        df.chmod(0o755)

    def calls(self) -> list[Call]:
        calls = []
        for path in sorted((self.stub / "calls").iterdir()):
            database, file, args, sql = path.read_text().split("\n", 3)
            calls.append(
                Call(
                    database=database.removeprefix("db="),
                    file=file.removeprefix("file="),
                    args=args.removeprefix("args="),
                    sql=sql,
                )
            )
        return calls

    def replays(self) -> list[Call]:
        return [call for call in self.calls() if call.file]

    def renames(self) -> list[Call]:
        return [call for call in self.calls() if call.is_swap]

    def ledger_refreshes(self) -> list[int]:
        """The positions of the ledger refreshes among all calls."""
        return [i for i, call in enumerate(self.calls()) if call.is_ledger_refresh]

    def run(self, **env: str) -> subprocess.CompletedProcess[str]:
        inherited = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("POSTGRES_")
            and key not in {"CONFIRM_SWAP", "TERMINATE_SESSIONS", "ALLOW_LOW_DISK"}
        }
        return subprocess.run(
            ["sh", str(self.script), str(self.dump)],
            env={
                **inherited,
                "PATH": f"{self.dir / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "PSQL_STUB": str(self.stub),
                "POSTGRES_HOST": "postgres",
                "POSTGRES_PORT": "5432",
                "POSTGRES_DB": LIVE,
                "POSTGRES_USER": "jasmin",
                "POSTGRES_PASSWORD": "secret",
                "BACKUP_ENCRYPTION_KEY": "key",
                "ALLOW_MISSING_GDPR_LEDGER": "1",
                # Where the script stages the decrypted dump; never the
                # machine's own temp directory, which it would sweep.
                "TMPDIR": str(self.dir / "tmp"),
                **env,
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )


@pytest.fixture
def restore(tmp_path: Path) -> Restore:
    if not RESTORE_SH.is_file():
        pytest.skip("backups/restore.sh is not in this checkout")
    restore = Restore(dir=tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stubs = (
        ("psql", _PSQL),
        ("gpg", _GPG),
        ("sleep", _SLEEP),
        ("backup.sh", _BACKUP_SH),
        ("flock", _FLOCK),
    )
    for name, body in stubs:
        stub = bin_dir / name
        stub.write_text(body)
        stub.chmod(0o755)
    script = RESTORE_SH.read_text()
    assert BACKUP_SH_IN_IMAGE in script
    assert BACKUP_DIR_IN_IMAGE in script
    backup_dir = tmp_path / "backup_dir"
    backup_dir.mkdir()
    restore.script.write_text(
        script.replace(BACKUP_SH_IN_IMAGE, str(bin_dir / "backup.sh")).replace(
            BACKUP_DIR_IN_IMAGE, f'BACKUP_DIR="{backup_dir}"'
        )
    )
    (restore.stub / "calls").mkdir(parents=True)
    (tmp_path / "tmp").mkdir()
    restore.set_databases("postgres", "glitchtip", LIVE)
    restore.dump.parent.mkdir()
    restore.dump.write_bytes(gzip.compress(b"SELECT 1;\n" + DUMP_END))
    return restore


@pytest.mark.parametrize(
    "script",
    [
        REPO_ROOT / "backups" / "backup.sh",
        RESTORE_SH,
        RESTORE_DRILL_SH,
    ],
    ids=lambda path: path.name,
)
def test_no_script_puts_the_passphrase_on_gpgs_command_line(script):
    # ps shows every process's arguments; --passphrase-fd reads it from a pipe.
    assert "--passphrase " not in script.read_text()


def test_the_drill_unpacks_media_with_the_documented_command():
    # Step 3 in the header of restore.sh and the drill's media step are two
    # copies of one command: the backup image decrypts and the app's image
    # unpacks as its own user, because the service drops every capability and
    # root has no way into the volume.
    if not RESTORE_SH.is_file() or not RESTORE_DRILL_SH.is_file():
        pytest.skip("restore.sh or restore_drill.sh is not in this checkout")
    procedure = RESTORE_SH.read_text()
    drill = RESTORE_DRILL_SH.read_text()
    decrypt = 'gpg --batch --quiet --decrypt --passphrase-fd 0 "/backups/$1" | gunzip'

    for script in (procedure, drill):
        assert decrypt in script
        assert "-C /app/media -xf -" in script
        assert "--user root" not in script
    assert "--entrypoint tar huey" in procedure
    assert "--entrypoint tar" in drill
    assert "--cap-drop ALL" in drill


@pytest.mark.parametrize(
    ("live_rows", "missing", "warned"),
    [
        ("public\ttenants\t2\nfarm\tmember\t12\n", "none", False),
        (
            "public\ttenants\t2\nfarm\tmember\t12\nnew_farm\tmember\t7\n",
            "new_farm",
            True,
        ),
    ],
    ids=["the-same-farms", "a-farm-only-live"],
)
def test_the_drill_names_a_farm_the_backup_lacks(tmp_path, live_rows, missing, warned):
    # The drill's own comparison, run on two prepared table lists.
    if not RESTORE_DRILL_SH.is_file():
        pytest.skip("restore_drill.sh is not in this checkout")
    drill = RESTORE_DRILL_SH.read_text()
    comparison = drill[
        drill.index("# ── Row-count comparison") : drill.index("# ── The app against")
    ]
    (tmp_path / "sandbox").write_text("public\ttenants\t2\nfarm\tmember\t10\n")
    (tmp_path / "live").write_text(live_rows)
    log = tmp_path / "log.md"

    result = subprocess.run(
        [
            "bash",
            "-c",
            "set -euo pipefail\n"
            'cd "$1"\n'
            "OUTPUT_FILE=log.md SANDBOX_CONTAINER=sandbox SANDBOX_USER=u\n"
            "SANDBOX_DB=d PROD_POSTGRES_CONTAINER=live PROD_USER=u PROD_DB=d\n"
            'table_rows() { cat "$1"; }\n'
            f"{comparison}\n"
            'echo "missing: $MISSING_STATUS"\n',
            "bash",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert "| farm | member | 10 | 12 | +2 |" in log.read_text()
    assert f"missing: {missing}" in result.stdout
    assert ("not in this backup" in result.stderr) == warned
    assert ("| new_farm | member | n/a | 7 | n/a |" in log.read_text()) == warned


def test_the_drill_hands_docker_the_keys_by_name():
    # ps shows docker's arguments: "-e KEY" takes the value from the
    # environment, "-e KEY=value" would put it on the command line.
    if not RESTORE_DRILL_SH.is_file():
        pytest.skip("restore_drill.sh is not in this checkout")
    drill = RESTORE_DRILL_SH.read_text()

    assert "-e FIELD_ENCRYPTION_KEY" in drill
    assert "-e INVOICE_HASH_KEY" in drill
    assert not re.search(
        r"-e (BACKUP_ENCRYPTION_KEY|FIELD_ENCRYPTION_KEY"
        r"|INVOICE_HASH_KEY(_FALLBACKS)?)=",
        drill,
    )


@pytest.mark.parametrize(
    "path",
    [
        RESTORE_SH,
        DJANGO_CORE / "docker_entrypoint.sh",
        DJANGO_CORE / "apps/gdpr/management/commands/replay_gdpr_deletions.py",
        REPO_ROOT / "scripts" / "deploy.sh",
        REPO_ROOT / "scripts" / "rollback.sh",
    ],
    ids=lambda path: path.name,
)
def test_every_script_spells_the_restore_mark_alike(path):
    # The restore sets the mark, the entrypoint and the deploy scripts look for
    # it and the replay removes it: one copy spelt otherwise would open the
    # database before its replay, or never.
    if not path.is_file():
        pytest.skip(f"{path.name} is not in this checkout")
    assert MARK in path.read_text()


class TestTheDecryptedCopy:
    """The plaintext dump stays out of the backup directory, whose readers
    expect ciphertext, and nothing of it outlives the run."""

    def test_it_stays_out_of_the_backups_and_goes_at_the_end(self, restore):
        work = restore.dir / "work"
        work.mkdir()

        result = restore.run(CONFIRM_SWAP="1", TMPDIR=str(work))

        assert result.returncode == 0, result.stderr
        [replay] = restore.replays()
        assert Path(replay.file).parent.parent == work
        assert list(work.iterdir()) == []
        assert list(restore.dump.parent.iterdir()) == [restore.dump]

    def test_a_copy_a_killed_run_left_goes_once_a_day_old(self, restore):
        work = restore.dir / "work"
        killed = work / "restore.killed"
        killed.mkdir(parents=True)
        (killed / "dump.sql").write_text("plaintext")
        day_old = time.time() - 25 * 3600
        os.utime(killed, (day_old, day_old))
        running = work / "restore.running"
        running.mkdir()

        restore.run(CONFIRM_SWAP="1", TMPDIR=str(work))

        assert not killed.exists()
        assert running.exists()


class TestRestoreIntoANewDatabase:
    def test_the_dump_goes_into_a_new_database_and_the_names_swap(self, restore):
        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert [call.database for call in restore.replays()] == [RESTORE]
        [swap] = restore.renames()
        assert swap.sql.index("BEGIN;") < swap.sql.index("ALTER DATABASE")
        assert swap.sql.count("ALTER DATABASE") == 2
        assert swap.sql.rstrip().endswith("COMMIT;")
        databases = restore.databases()
        [replaced] = [name for name in databases if name.startswith(f"{LIVE}_pre_")]
        assert replaced.startswith(f"{LIVE}_pre_restore_")
        assert databases == {"postgres", "glitchtip", LIVE, replaced}
        assert f"dropdb -U jasmin {replaced}" in result.stdout

    def test_the_replay_runs_without_one_transaction_around_it(self, restore):
        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        [replay] = restore.replays()
        assert "--single-transaction" not in replay.args
        assert "ON_ERROR_STOP=1" in replay.args

    def test_the_new_database_is_created_before_the_replay(self, restore):
        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        calls = restore.calls()
        create = next(i for i, c in enumerate(calls) if "CREATE DATABASE" in c.sql)
        replay = next(i for i, c in enumerate(calls) if c.file)
        assert create < replay
        assert "TEMPLATE template0" in calls[create].sql

    def test_a_leftover_copy_is_dropped_first(self, restore):
        restore.set_databases("postgres", LIVE, RESTORE)

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert f"Dropping {RESTORE}, left over" in result.stdout
        calls = restore.calls()
        drop = next(i for i, c in enumerate(calls) if "DROP DATABASE" in c.sql)
        create = next(i for i, c in enumerate(calls) if "CREATE DATABASE" in c.sql)
        assert drop < create

    def test_without_a_live_database_the_copy_is_only_renamed(self, restore):
        restore.set_databases("postgres")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert len(restore.renames()) == 1
        assert restore.databases() == {"postgres", LIVE}
        assert f"Renaming {RESTORE} to {LIVE}" in result.stdout
        assert len(restore.ledger_refreshes()) == 1

    def test_the_swap_back_sets_the_restored_copy_aside_under_a_name_kept(
        self, restore
    ):
        # The next run drops <db>_restore, with what the app wrote to it.
        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert f'RENAME TO "{LIVE}_restored_' in result.stdout
        assert f'RENAME TO "{RESTORE}"' not in result.stdout
        assert "ledger --strict" in result.stdout

    @pytest.mark.parametrize("databases", [("postgres", LIVE), ("postgres",)])
    def test_the_banner_says_what_the_restore_undid(self, restore, databases):
        # A farm has to know before its office can work in the app again.
        restore.set_databases(*databases)

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        start = result.stdout.index("docker compose up -d backend huey")
        assert result.stdout.index("do NOT upload its file") < start
        assert result.stdout.index(f"-newer {restore.dump}") < start
        assert result.stdout.index("scripts/check_encrypted_values.py") < start

    @pytest.mark.parametrize("known", [("farm: run A",), ()])
    def test_it_names_what_only_the_replaced_database_sent_out(self, restore, known):
        restore.send_out(replaced=(*known, "farm: run B"), restored=known)

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        start = result.stdout.index("docker compose up -d backend huey")
        assert result.stdout.index("    farm: run B\n") < start
        assert "farm: run A" not in result.stdout

    def test_it_says_when_nothing_sent_out_is_concerned(self, restore):
        restore.send_out(replaced=("farm: run A",), restored=("farm: run A",))

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert "No exported billing run" in result.stdout

    def test_a_list_it_cannot_read_leaves_the_restore_standing(self, restore):
        restore.fail_the_sent_out_query()

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert len(restore.renames()) == 1
        assert "could not be read" in result.stdout
        assert "No exported billing run" not in result.stdout

    def test_without_a_replaced_database_nothing_is_compared(self, restore):
        restore.set_databases("postgres")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert not any("payments_billingrun" in call.sql for call in restore.calls())
        assert "No exported billing run" not in result.stdout

    def test_no_temp_file_is_left_next_to_the_dump(self, restore):
        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert sorted(p.name for p in restore.dump.parent.iterdir()) == [
            restore.dump.name
        ]


class TestTheLiveDatabaseStaysAsItWas:
    def test_a_dump_cut_short_is_refused_before_anything_is_created(self, restore):
        restore.dump.write_bytes(gzip.compress(b"--\n-- PostgreSQL database dump\n"))

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert not any("CREATE DATABASE" in call.sql for call in restore.calls())
        assert restore.replays() == []
        assert restore.renames() == []
        assert restore.databases() == {"postgres", "glitchtip", LIVE}
        assert "does not end like a complete pg_dump" in result.stderr
        assert sorted(p.name for p in restore.dump.parent.iterdir()) == [
            restore.dump.name
        ]

    def test_a_failed_restore_drops_the_new_database(self, restore):
        restore.fail_the_replay()

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode != 0
        assert [call.database for call in restore.replays()] == [RESTORE]
        assert restore.renames() == []
        assert restore.databases() == {"postgres", "glitchtip", LIVE}
        assert f"{LIVE} is unchanged" in result.stderr

    def test_a_dump_that_creates_its_database_is_refused(self, restore):
        # pg_dump --create: loaded, it would drop the live database by name.
        restore.dump.write_bytes(
            gzip.compress(
                b"DROP DATABASE IF EXISTS jasmin;\nCREATE DATABASE jasmin;\n"
                b"\\connect jasmin\nSELECT 1;\n" + DUMP_END
            )
        )

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert "drops, creates or connects to whole databases" in result.stderr
        assert not any("CREATE DATABASE" in call.sql for call in restore.calls())
        assert restore.replays() == []
        assert restore.databases() == {"postgres", "glitchtip", LIVE}

    def test_a_disk_without_room_for_the_copy_is_refused(self, restore):
        restore.leave_no_room()

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert "100 KiB free" in result.stderr
        assert not any("CREATE DATABASE" in call.sql for call in restore.calls())
        assert restore.databases() == {"postgres", "glitchtip", LIVE}

    def test_the_unpacked_dump_counts_twice_before_it_is_unpacked(self, restore):
        # 2 MiB of SQL that compresses to a few KiB: the live database's
        # 1024 KiB and the dump twice need 5120 KiB, more than the 4000 free.
        restore.dump.write_bytes(
            gzip.compress(b"-- padding\n" * (2 * 1024 * 1024 // 11) + DUMP_END)
        )
        restore.leave_no_room(free_kb=4000)

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert "the dump 2048 KiB unpacked" in result.stderr
        assert not any("CREATE DATABASE" in call.sql for call in restore.calls())

    def test_allow_low_disk_restores_on_a_full_disk(self, restore):
        restore.leave_no_room()

        result = restore.run(CONFIRM_SWAP="1", ALLOW_LOW_DISK="1")

        assert result.returncode == 0, result.stderr
        assert "restoring anyway (ALLOW_LOW_DISK=1)" in result.stderr
        assert len(restore.renames()) == 1

    def test_a_copy_without_tables_is_not_swapped(self, restore):
        restore.restore_no_tables()

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert f"{RESTORE} holds no tables" in result.stderr
        assert restore.renames() == []
        assert LIVE in restore.databases()

    def test_a_second_run_is_refused_while_one_runs(self, restore):
        restore.hold_the_lock()

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert "another restore is running" in result.stderr
        assert restore.calls() == []
        assert restore.databases() == {"postgres", "glitchtip", LIVE}

    def test_without_a_confirmation_nothing_is_renamed(self, restore):
        result = restore.run()

        assert result.returncode == 0, result.stderr
        assert [call.database for call in restore.replays()] == [RESTORE]
        assert restore.renames() == []
        assert restore.databases() == {"postgres", "glitchtip", LIVE, RESTORE}
        assert f"Not swapped: {LIVE} is unchanged" in result.stdout


class TestSessionsOnTheLiveDatabase:
    def test_a_connected_session_blocks_the_swap(self, restore):
        restore.connect_session()

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert restore.renames() == []
        assert not any(call.is_termination for call in restore.calls())
        assert SESSION in result.stderr
        assert restore.databases() == {"postgres", "glitchtip", LIVE, RESTORE}

    def test_terminate_sessions_ends_them_and_swaps(self, restore):
        restore.connect_session()

        result = restore.run(CONFIRM_SWAP="1", TERMINATE_SESSIONS="1")

        assert result.returncode == 0, result.stderr
        calls = restore.calls()
        terminate = next(i for i, c in enumerate(calls) if c.is_termination)
        swap = next(i for i, c in enumerate(calls) if c.is_swap)
        assert terminate < swap
        assert RESTORE not in restore.databases()

    def test_sessions_back_after_ending_them_block_the_swap(self, restore):
        # The app still runs and reconnects on its next request.
        restore.connect_session()
        restore.let_sessions_come_back()

        result = restore.run(CONFIRM_SWAP="1", TERMINATE_SESSIONS="1")

        assert result.returncode == 1
        assert any(call.is_termination for call in restore.calls())
        assert restore.renames() == []
        assert f"sessions keep connecting to {LIVE}" in result.stderr
        assert restore.databases() == {"postgres", "glitchtip", LIVE, RESTORE}

    def test_an_app_between_requests_blocks_the_swap(self, restore):
        # Not there at the start, then seen at the swap, gone at the next
        # look and back again: an app opening a session per request.
        restore.connect_session()
        restore.connect_now_and_then("-+-+")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert not any(call.is_termination for call in restore.calls())
        assert restore.renames() == []
        assert f"sessions keep connecting to {LIVE}" in result.stderr
        assert restore.databases() == {"postgres", "glitchtip", LIVE, RESTORE}

    def test_an_app_seen_only_while_watching_blocks_the_swap(self, restore):
        # Between two requests at the first looks, then connected again.
        restore.connect_session()
        restore.connect_now_and_then("--+")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert restore.renames() == []
        assert f"sessions keep connecting to {LIVE}" in result.stderr
        assert restore.databases() == {"postgres", "glitchtip", LIVE, RESTORE}

    def test_a_brief_session_that_ends_does_not_block_the_swap(self, restore):
        # Seen once at the swap, like the ledger cron's, and not again.
        restore.connect_session()
        restore.connect_now_and_then("-+-")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert len(restore.renames()) == 1
        assert RESTORE not in restore.databases()

    def test_an_autovacuum_worker_does_not_hold_up_the_swap(self, restore):
        restore.connect_session(row=AUTOVACUUM, backend_type="autovacuum worker")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert AUTOVACUUM not in result.stderr
        assert not any(call.is_termination for call in restore.calls())
        assert len(restore.renames()) == 1
        assert RESTORE not in restore.databases()


class TestTheLedgerBeforeTheSwap:
    @pytest.mark.parametrize("with_session", [False, True])
    def test_it_is_refreshed_again_right_before_the_swap(self, restore, with_session):
        env = {"CONFIRM_SWAP": "1"}
        if with_session:
            restore.connect_session()
            env["TERMINATE_SESSIONS"] = "1"

        result = restore.run(**env)

        assert result.returncode == 0, result.stderr
        calls = restore.calls()
        first, second = restore.ledger_refreshes()
        replay = next(i for i, c in enumerate(calls) if c.file)
        swap = next(i for i, c in enumerate(calls) if c.is_swap)
        last_check = max(
            i for i, c in enumerate(calls) if c.is_session_check or c.is_termination
        )
        assert first < replay < last_check < second < swap

    def test_both_refreshes_fail_on_a_tenant_they_could_not_read(self, restore):
        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        calls = restore.calls()
        assert [calls[i].args for i in restore.ledger_refreshes()] == [
            "ledger --strict",
            "ledger --strict",
        ]

    def test_a_failed_refresh_refuses_the_swap(self, restore):
        restore.fail_ledger_refresh(2)

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert len(restore.ledger_refreshes()) == 2
        assert restore.renames() == []
        assert "could not refresh the GDPR deletion ledger" in result.stderr
        assert restore.databases() == {"postgres", "glitchtip", LIVE, RESTORE}

    def test_a_live_database_it_never_could_read_still_swaps(self, restore):
        restore.fail_ledger_refresh(1)
        restore.fail_ledger_refresh(2)

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert len(restore.ledger_refreshes()) == 2
        assert len(restore.renames()) == 1
        assert "before the swap either" in result.stderr

    def test_tenants_unreadable_both_times_still_swap(self, restore):
        restore.skip_tenants_in_ledger_refresh(1, "t1", "t2")
        restore.skip_tenants_in_ledger_refresh(2, "t2")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert len(restore.renames()) == 1
        assert "before the swap either" in result.stderr

    @pytest.mark.parametrize(
        ("first", "second"),
        [
            ("full", ["t1"]),
            (["t1"], ["t2"]),
            (["t1"], ["t1", "t2"]),
            (["t10"], ["t1"]),
            (["t1"], "failed"),
            (["t1"], []),
        ],
        ids=[
            "full-then-partial",
            "another-tenant",
            "one-more-tenant",
            "a-name-another-starts-with",
            "partial-then-failed",
            "partial-then-unnamed",
        ],
    )
    def test_a_refresh_reaching_less_than_the_first_refuses_the_swap(
        self, restore, first, second
    ):
        if first != "full":
            restore.skip_tenants_in_ledger_refresh(1, *first)
        if second == "failed":
            restore.fail_ledger_refresh(2)
        else:
            restore.skip_tenants_in_ledger_refresh(2, *second)

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 1
        assert restore.renames() == []
        assert "as far as at the start" in result.stderr
        assert restore.databases() == {"postgres", "glitchtip", LIVE, RESTORE}
        if second in (["t2"], ["t1", "t2"]):
            assert "the deletion log of t2 could be read at the start" in result.stderr

    def test_a_tenant_readable_again_before_the_swap_swaps(self, restore):
        restore.skip_tenants_in_ledger_refresh(1, "t1")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert len(restore.renames()) == 1
        assert "before the swap either" not in result.stderr

    def test_an_older_backup_sh_is_warned_about(self, restore):
        older = _BACKUP_SH.replace(
            '    cat "$stub/refresh_partial_$runs" > "$LEDGER_SKIPPED_FILE"\n', ""
        )
        assert "LEDGER_SKIPPED_FILE" not in older
        (restore.dir / "bin" / "backup.sh").write_text(older)

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert "doesn't name the tenants it can't read" in result.stderr
        assert len(restore.renames()) == 1

    def test_the_current_backup_sh_is_not_warned_about(self, restore):
        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert "doesn't name the tenants" not in result.stderr

    def test_a_first_refresh_naming_no_tenant_counts_as_failed(self, restore):
        restore.skip_tenants_in_ledger_refresh(1)
        restore.skip_tenants_in_ledger_refresh(2, "t1")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert "could not refresh the ledger (above)" in result.stderr
        assert len(restore.renames()) == 1


class TestTheRestoredCopyIsMarked:
    """With a ledger to replay, the swap marks the copy it puts in place, and
    backend and huey stay off it until the replay has removed the mark."""

    def test_the_swap_marks_the_copy_in_the_same_transaction(self, restore):
        restore.ledger.write_text("")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        [swap] = restore.renames()
        assert (
            swap.sql.index("BEGIN;")
            < swap.sql.index("COMMENT ON DATABASE")
            < swap.sql.index("COMMIT;")
        )
        assert f"mark={MARK}" in swap.args
        assert "marked=1" in swap.args
        assert "refuse to start" in result.stdout

    def test_without_a_ledger_the_copy_is_not_marked(self, restore):
        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        [swap] = restore.renames()
        assert "marked=0" in swap.args
        assert "refuse to start" not in result.stdout

    def test_an_unconfirmed_copy_is_not_marked(self, restore):
        restore.ledger.write_text("")

        result = restore.run()

        assert result.returncode == 0, result.stderr
        assert restore.renames() == []
        assert not any("COMMENT ON DATABASE" in call.sql for call in restore.calls())

    def test_the_printed_swap_back_marks_the_database_it_brings_back(self, restore):
        restore.ledger.write_text("")

        result = restore.run(CONFIRM_SWAP="1")

        assert result.returncode == 0, result.stderr
        assert f'COMMENT ON DATABASE "{LIVE}_pre_restore_' in result.stdout
        assert f"$${MARK}$$" in result.stdout
