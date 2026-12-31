"""``backups/backup.sh`` only ever adds to the GDPR deletion ledger.

The ledger keeps an erasure after a restore has taken its log row out of the
database, so an export may add lines but must never leave fewer. The nightly
run and the container start call ``export_gdpr_ledger || LEDGER_FAILED=1``,
which turns ``set -e`` off inside the function: every step has to check its own
status, or a merge a full disk cut short replaces the ledger, and its off-host
copy with it. These tests run the script's ledger section under ``sh`` in that state,
with ``psql``, ``flock``, the encryption and the off-host push stubbed, and
``sort``, ``mv`` or ``mktemp`` failing the way they fail on a full disk.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

BACKUP_SH = Path(__file__).resolve().parents[5] / "backups" / "backup.sh"
LEDGER_NAME = "gdpr-deletion-ledger.jsonl"
UNPUSHED_NAME = f"{LEDGER_NAME}.gpg.unpushed"
SCRATCH_PREFIX = ".gdpr-ledger-scratch."

SEEDED = sorted(f'{{"id": "erasure-{n:04d}", "schema": "t1"}}' for n in range(40))
NEW_ENTRY = '{"id": "new-0001", "schema": "t2"}'

# Sets -e like the script and calls the export the way its callers do, so the
# function body runs with -e off; LEDGER_STRICT=1 asks for the strict export.
# The push fails, as push_offsite does, while the file push.fails exists, and
# the encryption while encrypt.fails does.
_HARNESS = """set -eu
BACKUP_DIR="$1"
DB_HOST=postgres DB_PORT=5432 DB_USER=backup DB_NAME=jasmin
RCLONE_REMOTE="${RCLONE_REMOTE:-}"
OFFSITE_FAILED=0
encrypt_gpg() { [ ! -f "${BACKUP_DIR}/encrypt.fails" ] && cat > "$1"; }
decrypt_gpg() { [ ! -f "${BACKUP_DIR}/decrypt.fails" ] && cat "$1"; }
push_offsite() {
    if [ -f "${BACKUP_DIR}/push.fails" ]; then
        OFFSITE_FAILED=1
    else
        cp "$1" "${BACKUP_DIR}/pushed.gpg"
    fi
}
@LEDGER_SECTION@
status=0
export_gdpr_ledger ${LEDGER_STRICT:+strict} || status=$?
echo "export returned ${status}"
echo "ledger failed: ${LEDGER_FAILED:-0}"
exit "$status"
"""

# The script's own dispatch, set -e on, as restore.sh and cron call it:
# ``sh -c <this> sh <backups dir> ledger [--strict]``.
_DISPATCH_HARNESS = """set -eu
BACKUP_DIR="$1"
shift
DB_HOST=postgres DB_PORT=5432 DB_USER=backup DB_NAME=jasmin
RCLONE_REMOTE=""
OFFSITE_FAILED=0
encrypt_gpg() { cat > "$1"; }
decrypt_gpg() { cat "$1"; }
push_offsite() { cp "$1" "${BACKUP_DIR}/pushed.gpg"; }
@LEDGER_SECTION@
@DISPATCH@"""

# psql reads its SQL from stdin, kept in <schema>.sql (list.sql for the tenant
# list), and gets the schema as the variable ``schema``. It prints the tenant
# list, then per tenant what <schema>.out holds, exiting with the status in
# <schema>.status (0 when there is none). <schema>.login keeps the role and the
# password it was called with.
_PSQL = """bin=$(dirname "$0")
schema="" user="" prev=""
for arg in "$@"; do
    case "$arg" in
        schema=*) schema="${arg#schema=}" ;;
    esac
    [ "$prev" != "-U" ] || user="$arg"
    prev="$arg"
done
cat > "$bin/${schema:-list}.sql"
echo "$user ${PGPASSWORD:-}" > "$bin/${schema:-list}.login"
if [ -z "$schema" ]; then
    printf 't1\\nt2\\n'
    exit 0
fi
cat "$bin/$schema.out"
exit "$(cat "$bin/$schema.status" 2>/dev/null || echo 0)"
"""

# The remote holds what offsite.gpg holds, or no ledger while that file is
# missing; ``lsf`` exits with the status in lsf.status (0 when there is none).
_RCLONE = """bin=$(dirname "$0")
case "$1" in
    lsf)
        status=$(cat "$bin/lsf.status" 2>/dev/null || echo 0)
        if [ "$status" -ne 0 ]; then
            echo "rclone: lsf said ${status}" >&2
            exit "$status"
        fi
        [ ! -f "$bin/offsite.gpg" ] || echo gdpr-deletion-ledger.jsonl.gpg
        ;;
    copyto) cp "$bin/offsite.gpg" "$3" ;;
esac
"""
OFFSITE_ONLY = '{"id": "offsite-0001", "schema": "t1"}'
LATER_ENTRY = '{"id": "new-0002", "schema": "t2"}'


@dataclass
class Backups:
    dir: Path
    bin: Path

    @property
    def ledger(self) -> Path:
        return self.dir / LEDGER_NAME

    @property
    def encrypted(self) -> Path:
        return self.dir / f"{LEDGER_NAME}.gpg"

    @property
    def pushed(self) -> Path:
        return self.dir / "pushed.gpg"

    def tenant_rows(self, schema: str, text: str, status: int = 0) -> None:
        (self.bin / f"{schema}.out").write_text(text)
        (self.bin / f"{schema}.status").write_text(f"{status}\n")

    def stub(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    @property
    def unpushed(self) -> Path:
        return self.dir / UNPUSHED_NAME

    def leftovers(self) -> list[str]:
        return [p.name for p in self.dir.iterdir() if p.name.startswith(SCRATCH_PREFIX)]


@pytest.fixture
def ledger_section() -> str:
    if not BACKUP_SH.is_file():
        pytest.skip("backups/backup.sh is not in this checkout")
    script = BACKUP_SH.read_text()
    return script[
        script.index("# ── GDPR deletion ledger") : script.index("# ── Media backup")
    ]


@pytest.fixture
def backups(tmp_path: Path) -> Backups:
    backups = Backups(dir=tmp_path / "backups", bin=tmp_path / "bin")
    backups.dir.mkdir()
    backups.bin.mkdir()
    seeded = "".join(f"{line}\n" for line in SEEDED)
    backups.ledger.write_text(seeded)
    backups.encrypted.write_text(seeded)
    backups.stub("psql", _PSQL)
    backups.stub("flock", "exit 0\n")
    backups.tenant_rows("t1", f"{SEEDED[0]}\n")
    backups.tenant_rows("t2", f"{NEW_ENTRY}\n")
    return backups


def _env(backups: Backups, **extra: str) -> dict[str, str]:
    return {
        **{
            key: value
            for key, value in os.environ.items()
            if key
            not in {
                "APP_DB_PASSWORD",
                "APP_DB_USER",
                "LEDGER_SKIPPED_FILE",
                "LEDGER_STRICT",
                "PGPASSWORD",
                "RCLONE_REMOTE",
            }
        },
        "PATH": f"{backups.bin}{os.pathsep}{os.environ['PATH']}",
        "LC_ALL": "C",
        **extra,
    }


def run_export(
    backups: Backups,
    ledger_section: str,
    *,
    strict: bool = False,
    skipped_file: Path | None = None,
    remote: str = "",
    **environment: str,
) -> subprocess.CompletedProcess[str]:
    extra = {"LEDGER_STRICT": "1"} if strict else {}
    extra.update(environment)
    if skipped_file is not None:
        extra["LEDGER_SKIPPED_FILE"] = str(skipped_file)
    if remote:
        extra["RCLONE_REMOTE"] = remote
    return subprocess.run(
        [
            "sh",
            "-c",
            _HARNESS.replace("@LEDGER_SECTION@", ledger_section),
            "sh",
            str(backups.dir),
        ],
        env=_env(backups, **extra),
        capture_output=True,
        text=True,
        timeout=60,
    )


def run_dispatch(
    backups: Backups, ledger_section: str, *args: str, **extra: str
) -> subprocess.CompletedProcess[str]:
    script = BACKUP_SH.read_text()
    dispatch = script[script.index('case "${1:-scheduled}" in') :]
    harness = _DISPATCH_HARNESS.replace("@LEDGER_SECTION@", ledger_section).replace(
        "@DISPATCH@", dispatch
    )
    return subprocess.run(
        ["sh", "-c", harness, "sh", str(backups.dir), *args],
        env=_env(backups, **extra),
        capture_output=True,
        text=True,
        timeout=60,
    )


def assert_ledger_untouched(backups: Backups) -> None:
    seeded = "".join(f"{line}\n" for line in SEEDED)
    assert backups.ledger.read_text() == seeded
    assert backups.encrypted.read_text() == seeded
    assert not backups.pushed.exists()
    assert backups.leftovers() == []


def _failing_sort(status: int) -> str:
    """A sort that prints the first 150 bytes of its output, cutting a line in
    two, and exits with ``status``; after one such run it works again."""
    real_sort = shutil.which("sort")
    assert real_sort, "the tests need a sort on PATH"
    return (
        'if [ ! -f "$(dirname "$0")/sort.failed" ]; then\n'
        '    touch "$(dirname "$0")/sort.failed"\n'
        f'    "{real_sort}" "$@" | head -c 150\n'
        f"    exit {status}\n"
        "fi\n"
        f'exec "{real_sort}" "$@"\n'
    )


class TestLedgerExport:
    def test_a_new_entry_is_merged_encrypted_and_pushed(self, backups, ledger_section):
        result = run_export(backups, ledger_section)

        assert result.returncode == 0, result.stderr
        assert backups.ledger.read_text().splitlines() == sorted([*SEEDED, NEW_ENTRY])
        assert backups.encrypted.read_text() == backups.ledger.read_text()
        assert backups.pushed.read_text() == backups.ledger.read_text()
        assert backups.leftovers() == []

    def test_each_table_is_locked_and_checked_before_it_is_read(
        self, backups, ledger_section
    ):
        # The app writes these tables and names the schemas: a schema reaches
        # psql as a variable it quotes, and a view put under a table's name
        # would run the app's code.
        result = run_export(backups, ledger_section)

        assert result.returncode == 0, result.stderr
        tenant_sql = (backups.bin / "t1.sql").read_text()
        assert "t1" not in tenant_sql
        assert (
            tenant_sql.index('LOCK TABLE :"schema".gdpr_deletionlog')
            < tenant_sql.index("relkind = 'r'")
            < tenant_sql.index('FROM :"schema".gdpr_deletionlog t')
        )
        listing_sql = (backups.bin / "list.sql").read_text()
        assert (
            listing_sql.index("LOCK TABLE public.tenants_tenant")
            < listing_sql.index("relkind = 'r'")
            < listing_sql.index("SELECT schema_name FROM public.tenants_tenant")
        )

    @pytest.mark.parametrize(
        ("app_role", "login"),
        [
            ({"APP_DB_USER": "app", "APP_DB_PASSWORD": "app-pw"}, "app app-pw"),
            ({}, "backup superuser-pw"),
        ],
        ids=["app-role", "superuser-only"],
    )
    def test_the_rows_are_read_as_the_apps_role_where_there_is_one(
        self, backups, ledger_section, app_role, login
    ):
        # to_jsonb runs a column type's own cast to json, which the app's role
        # may have made.
        result = run_export(
            backups, ledger_section, PGPASSWORD="superuser-pw", **app_role
        )

        assert result.returncode == 0, result.stderr
        assert (backups.bin / "t1.login").read_text().strip() == login
        listing_login = (backups.bin / "list.login").read_text().strip()
        assert listing_login == "backup superuser-pw"

    def test_an_export_with_nothing_new_writes_nothing(self, backups, ledger_section):
        backups.tenant_rows("t2", f"{SEEDED[1]}\n")

        result = run_export(backups, ledger_section)

        assert result.returncode == 0, result.stderr
        assert_ledger_untouched(backups)

    def test_a_merge_the_disk_cut_short_changes_nothing(self, backups, ledger_section):
        backups.stub("sort", _failing_sort(status=2))

        result = run_export(backups, ledger_section)

        assert result.returncode == 1
        assert "cannot write the merged ledger" in result.stderr
        assert_ledger_untouched(backups)

    def test_a_cut_merge_that_sort_reports_as_written_changes_nothing(
        self, backups, ledger_section
    ):
        backups.stub("sort", _failing_sort(status=0))

        result = run_export(backups, ledger_section)

        assert result.returncode == 1
        assert "cannot write the merged ledger" in result.stderr
        assert_ledger_untouched(backups)

    def test_a_tenant_whose_read_fails_adds_nothing(self, backups, ledger_section):
        # psql printed a whole line and part of the next before it failed.
        backups.tenant_rows(
            "t1", '{"id": "cut-0001", "schema": "t1"}\n{"id": "cut-0', status=1
        )

        result = run_export(backups, ledger_section)

        assert result.returncode == 0, result.stderr
        assert "could not read t1.gdpr_deletionlog" in result.stderr
        # The monitor hears of it, though what could be read is merged.
        assert "ledger failed: 1" in result.stdout
        assert backups.ledger.read_text().splitlines() == sorted([*SEEDED, NEW_ENTRY])
        assert backups.leftovers() == []

    def test_a_scratch_directory_it_cannot_create_fails_the_export_not_the_script(
        self, backups, ledger_section
    ):
        backups.stub("mktemp", 'echo "mktemp: stub failure" >&2\nexit 1\n')

        result = run_export(backups, ledger_section)

        assert result.returncode == 1
        assert "export returned 1" in result.stdout
        assert backups.ledger.read_text().splitlines() == SEEDED
        assert not backups.pushed.exists()

    def test_a_lock_it_cannot_take_fails_the_export(self, backups, ledger_section):
        backups.stub("flock", "exit 1\n")

        result = run_export(backups, ledger_section)

        assert result.returncode == 1
        assert "cannot lock" in result.stderr
        assert_ledger_untouched(backups)

    def test_a_scratch_directory_a_killed_run_left_is_removed(
        self, backups, ledger_section
    ):
        (backups.dir / f"{SCRATCH_PREFIX}killed").mkdir()
        (backups.dir / f"{SCRATCH_PREFIX}killed" / "rows").write_text('{"id": "cut')

        result = run_export(backups, ledger_section)

        assert result.returncode == 0, result.stderr
        assert backups.leftovers() == []

    def test_scratch_files_an_older_script_left_are_removed(
        self, backups, ledger_section
    ):
        for suffix in ("rows", "part", "new"):
            (backups.dir / f"{LEDGER_NAME}.{suffix}").write_text('{"id": "cut')

        result = run_export(backups, ledger_section)

        assert result.returncode == 0, result.stderr
        for suffix in ("rows", "part", "new"):
            assert not (backups.dir / f"{LEDGER_NAME}.{suffix}").exists()

    def test_a_failed_replace_keeps_the_ledger(self, backups, ledger_section):
        backups.stub("mv", 'echo "mv: stub failure" >&2\nexit 1\n')

        result = run_export(backups, ledger_section)

        assert result.returncode == 1
        assert "cannot replace" in result.stderr
        assert "ledger updated" not in result.stdout
        assert_ledger_untouched(backups)


class TestStrictExport:
    def test_it_fails_on_a_tenant_it_could_not_read_after_merging_the_others(
        self, backups, ledger_section
    ):
        backups.tenant_rows("t1", "", status=1)

        result = run_export(backups, ledger_section, strict=True)

        assert result.returncode == 3
        assert "the strict export fails" in result.stderr
        assert backups.ledger.read_text().splitlines() == sorted([*SEEDED, NEW_ENTRY])
        assert backups.pushed.read_text() == backups.ledger.read_text()

    def test_it_passes_when_every_tenant_was_read(self, backups, ledger_section):
        result = run_export(backups, ledger_section, strict=True)

        assert result.returncode == 0, result.stderr

    def test_it_names_the_tenants_it_could_not_read(
        self, backups, ledger_section, tmp_path
    ):
        backups.tenant_rows("t1", "", status=1)
        backups.tenant_rows("t2", "", status=1)
        skipped = tmp_path / "skipped"
        skipped.write_text("")

        result = run_export(backups, ledger_section, strict=True, skipped_file=skipped)

        assert result.returncode == 3
        assert skipped.read_text() == "t1\nt2\n"

    def test_a_file_it_cannot_name_them_in_fails_it_outright(
        self, backups, ledger_section, tmp_path
    ):
        backups.tenant_rows("t1", "", status=1)

        result = run_export(
            backups,
            ledger_section,
            strict=True,
            skipped_file=tmp_path / "missing" / "skipped",
        )

        assert result.returncode == 1
        assert "cannot write" in result.stderr


class TestDispatch:
    def test_ledger_strict_ends_the_script_with_3(
        self, backups, ledger_section, tmp_path
    ):
        backups.tenant_rows("t1", "", status=1)
        skipped = tmp_path / "skipped"

        result = run_dispatch(
            backups,
            ledger_section,
            "ledger",
            "--strict",
            LEDGER_SKIPPED_FILE=str(skipped),
        )

        assert result.returncode == 3
        assert skipped.read_text() == "t1\n"
        assert backups.ledger.read_text().splitlines() == sorted([*SEEDED, NEW_ENTRY])

    def test_ledger_without_strict_carries_on_past_an_unreadable_tenant(
        self, backups, ledger_section
    ):
        backups.tenant_rows("t1", "", status=1)

        result = run_dispatch(backups, ledger_section, "ledger")

        assert result.returncode == 0, result.stderr

    def test_an_unknown_ledger_option_prints_the_usage(self, backups, ledger_section):
        result = run_dispatch(backups, ledger_section, "ledger", "--bogus")

        assert result.returncode == 2
        assert "Usage: backup.sh ledger [--strict]" in result.stderr
        assert_ledger_untouched(backups)


class TestEncryptedCopyRetries:
    def test_a_failed_push_is_retried_while_the_ledger_is_unchanged(
        self, backups, ledger_section
    ):
        (backups.dir / "push.fails").touch()

        failed = run_export(backups, ledger_section)

        assert failed.returncode == 0, failed.stderr
        assert backups.unpushed.exists()
        (backups.dir / "push.fails").unlink()

        retried = run_export(backups, ledger_section)

        assert retried.returncode == 0, retried.stderr
        assert backups.pushed.read_text() == backups.ledger.read_text()
        assert not backups.unpushed.exists()

    def test_a_copy_older_than_the_ledger_is_encrypted_again(
        self, backups, ledger_section
    ):
        backups.tenant_rows("t2", f"{SEEDED[1]}\n")
        backups.encrypted.write_text("an encryption cut short")
        hour_ago = backups.ledger.stat().st_mtime - 3600
        os.utime(backups.encrypted, (hour_ago, hour_ago))

        result = run_export(backups, ledger_section)

        assert result.returncode == 0, result.stderr
        assert backups.encrypted.read_text() == backups.ledger.read_text()
        assert backups.pushed.read_text() == backups.ledger.read_text()

    def test_a_failed_encryption_marks_the_run_for_the_heartbeat(
        self, backups, ledger_section
    ):
        (backups.dir / "encrypt.fails").touch()

        failed = run_export(backups, ledger_section)

        assert failed.returncode == 0, failed.stderr
        assert NEW_ENTRY in backups.ledger.read_text()
        assert "ledger failed: 1" in failed.stdout
        (backups.dir / "encrypt.fails").unlink()
        hour_ago = backups.ledger.stat().st_mtime - 3600
        os.utime(backups.encrypted, (hour_ago, hour_ago))

        retried = run_export(backups, ledger_section)

        assert "ledger failed: 0" in retried.stdout
        assert backups.pushed.read_text() == backups.ledger.read_text()

    def test_a_missing_copy_is_encrypted_again(self, backups, ledger_section):
        backups.tenant_rows("t2", f"{SEEDED[1]}\n")
        backups.encrypted.unlink()

        result = run_export(backups, ledger_section)

        assert result.returncode == 0, result.stderr
        assert backups.encrypted.read_text() == backups.ledger.read_text()
        assert backups.pushed.read_text() == backups.ledger.read_text()


class TestOffHostCopy:
    """A new copy never takes entries out of the one off-host: a rebuilt host
    has no ledger, and a directory brought back from an older copy a short one."""

    REMOTE = "storagebox:jasmin-backups"

    @pytest.fixture
    def offsite(self, backups) -> Path:
        backups.stub("rclone", _RCLONE)
        offsite = backups.bin / "offsite.gpg"
        offsite.write_text("".join(f"{line}\n" for line in [*SEEDED, OFFSITE_ONLY]))
        return offsite

    def test_a_host_without_a_ledger_starts_from_the_off_host_one(
        self, backups, ledger_section, offsite
    ):
        backups.ledger.unlink()
        backups.encrypted.unlink()

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 0, result.stderr
        everything = sorted([*SEEDED, OFFSITE_ONLY, NEW_ENTRY])
        assert backups.ledger.read_text().splitlines() == everything
        assert backups.pushed.read_text() == backups.ledger.read_text()
        assert backups.leftovers() == []

    def test_a_copy_fetched_by_hand_does_not_stand_in_for_the_missing_ledger(
        self, backups, ledger_section, offsite
    ):
        backups.ledger.unlink()
        backups.encrypted.write_text(offsite.read_text())

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 0, result.stderr
        assert backups.ledger.read_text().splitlines() == sorted(
            [*SEEDED, OFFSITE_ONLY, NEW_ENTRY]
        )
        assert backups.pushed.read_text() == backups.ledger.read_text()

    def test_a_copy_fetched_by_hand_that_does_not_decrypt_is_not_replaced(
        self, backups, ledger_section, offsite
    ):
        backups.ledger.unlink()
        backups.encrypted.write_text(offsite.read_text())
        (backups.dir / "decrypt.fails").touch()

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 1
        assert "this host has no ledger" in result.stderr
        assert not backups.ledger.exists()
        assert not backups.pushed.exists()

    @pytest.mark.parametrize("failing", ["lsf.status", "decrypt.fails"])
    def test_it_writes_no_ledger_while_the_off_host_one_cannot_be_read(
        self, backups, ledger_section, offsite, failing
    ):
        backups.ledger.unlink()
        backups.encrypted.unlink()
        if failing == "lsf.status":
            (backups.bin / failing).write_text("1\n")
        else:
            (backups.dir / failing).touch()

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 1
        assert "this host has no ledger" in result.stderr
        assert "RCLONE_REMOTE= backup" in result.stderr
        # A copy whose key is lost has to be moved aside: nothing replaces it.
        offsite_copy = f"{self.REMOTE}/{backups.ledger.name}.gpg"
        assert f"rclone moveto {offsite_copy} {offsite_copy}.unreadable" in (
            result.stderr
        )
        assert ("rclone: lsf said 1" in result.stderr) == (failing == "lsf.status")
        assert not backups.ledger.exists()
        assert not backups.pushed.exists()
        assert backups.leftovers() == []

    def test_a_remote_nothing_was_pushed_to_starts_a_new_ledger(
        self, backups, ledger_section, offsite
    ):
        backups.ledger.unlink()
        backups.encrypted.unlink()
        offsite.unlink()
        # rclone's "directory not found".
        (backups.bin / "lsf.status").write_text("3\n")

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 0, result.stderr
        assert "rclone: lsf said" not in result.stderr
        assert backups.ledger.read_text().splitlines() == sorted([SEEDED[0], NEW_ENTRY])
        assert backups.pushed.read_text() == backups.ledger.read_text()

    def test_a_remote_holding_dumps_but_no_ledger_starts_a_new_ledger(
        self, backups, ledger_section, offsite
    ):
        backups.ledger.unlink()
        backups.encrypted.unlink()
        # The directory is there, so the listing succeeds and is empty.
        offsite.unlink()

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 0, result.stderr
        assert backups.ledger.read_text().splitlines() == sorted([SEEDED[0], NEW_ENTRY])
        assert backups.pushed.read_text() == backups.ledger.read_text()

    def test_entries_only_the_off_host_one_holds_are_taken_in_before_a_push(
        self, backups, ledger_section, offsite
    ):
        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 0, result.stderr
        everything = sorted([*SEEDED, OFFSITE_ONLY, NEW_ENTRY])
        assert backups.ledger.read_text().splitlines() == everything
        assert backups.pushed.read_text() == backups.ledger.read_text()

    def test_its_own_last_copy_is_replaced_after_a_change_of_the_key(
        self, backups, ledger_section, offsite
    ):
        run_export(backups, ledger_section, remote=self.REMOTE)
        # What this host pushed last, which the new key no longer decrypts.
        offsite.write_text(backups.pushed.read_text())
        (backups.dir / "decrypt.fails").touch()
        backups.tenant_rows("t2", f"{NEW_ENTRY}\n{LATER_ENTRY}\n")

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 0, result.stderr
        assert "ledger failed: 0" in result.stdout
        assert LATER_ENTRY in backups.pushed.read_text()
        assert backups.pushed.read_text() == backups.ledger.read_text()

    def test_a_first_push_after_a_change_of_the_key_that_fails_is_retried(
        self, backups, ledger_section, offsite
    ):
        run_export(backups, ledger_section, remote=self.REMOTE)
        offsite.write_text(backups.pushed.read_text())
        (backups.dir / "decrypt.fails").touch()
        (backups.dir / "push.fails").touch()
        backups.tenant_rows("t2", f"{NEW_ENTRY}\n{LATER_ENTRY}\n")
        run_export(backups, ledger_section, remote=self.REMOTE)
        assert LATER_ENTRY not in backups.pushed.read_text()
        (backups.dir / "push.fails").unlink()

        retried = run_export(backups, ledger_section, remote=self.REMOTE)

        assert "ledger failed: 0" in retried.stdout
        assert LATER_ENTRY in backups.pushed.read_text()
        assert backups.pushed.read_text() == backups.ledger.read_text()

    def test_a_copy_fetched_by_hand_beside_a_new_ledger_is_not_replaced(
        self, backups, ledger_section, offsite
    ):
        # A ledger started from the database alone, and beside it the off-host
        # copy, which the current key doesn't open.
        backups.encrypted.write_text(offsite.read_text())
        (backups.dir / "decrypt.fails").touch()

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 0, result.stderr
        assert "cannot read the off-host copy" in result.stderr
        assert "ledger failed: 1" in result.stdout
        assert NEW_ENTRY in backups.ledger.read_text()
        assert not backups.pushed.exists()

    def test_a_ledger_started_again_does_not_replace_this_hosts_last_copy(
        self, backups, ledger_section, offsite
    ):
        run_export(backups, ledger_section, remote=self.REMOTE)
        offsite.write_text(backups.pushed.read_text())
        (backups.dir / "decrypt.fails").touch()
        backups.ledger.unlink()
        # Started from the database alone, without the remote.
        run_export(backups, ledger_section)
        # The stubbed push writes this without a remote too.
        backups.pushed.unlink()
        backups.tenant_rows("t2", f"{NEW_ENTRY}\n{LATER_ENTRY}\n")

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert "cannot read the off-host copy" in result.stderr
        assert "ledger failed: 1" in result.stdout
        assert not backups.pushed.exists()

    def test_a_restore_takes_in_the_off_host_entries_of_an_unchanged_ledger(
        self, backups, ledger_section, offsite
    ):
        # The database adds nothing, so nothing would be published.
        backups.tenant_rows("t2", f"{SEEDED[1]}\n")

        nightly = run_export(backups, ledger_section, remote=self.REMOTE)

        assert nightly.returncode == 0, nightly.stderr
        assert OFFSITE_ONLY not in backups.ledger.read_text()

        refresh = run_export(backups, ledger_section, strict=True, remote=self.REMOTE)

        assert refresh.returncode == 0, refresh.stderr
        assert backups.ledger.read_text().splitlines() == sorted(
            [*SEEDED, OFFSITE_ONLY]
        )

    def test_a_restore_goes_on_with_its_ledger_while_the_off_host_one_is_unreadable(
        self, backups, ledger_section, offsite
    ):
        backups.tenant_rows("t2", f"{SEEDED[1]}\n")
        (backups.bin / "lsf.status").write_text("1\n")

        refresh = run_export(backups, ledger_section, strict=True, remote=self.REMOTE)

        assert refresh.returncode == 0, refresh.stderr
        assert (
            "can't be read; the ledger holds what this host recorded" in refresh.stderr
        )
        assert backups.ledger.read_text().splitlines() == sorted(SEEDED)

    @pytest.mark.parametrize("failing", ["lsf.status", "decrypt.fails"])
    def test_an_off_host_one_it_cannot_read_is_not_replaced(
        self, backups, ledger_section, offsite, failing
    ):
        flag = (
            backups.bin / failing if failing == "lsf.status" else backups.dir / failing
        )
        flag.write_text("1\n")

        result = run_export(backups, ledger_section, remote=self.REMOTE)

        assert result.returncode == 0, result.stderr
        assert NEW_ENTRY in backups.ledger.read_text()
        assert not backups.pushed.exists()
        assert "ledger failed: 1" in result.stdout
        flag.unlink()
        hour_ago = backups.ledger.stat().st_mtime - 3600
        os.utime(backups.encrypted, (hour_ago, hour_ago))

        retried = run_export(backups, ledger_section, remote=self.REMOTE)

        assert "ledger failed: 0" in retried.stdout
        assert OFFSITE_ONLY in backups.pushed.read_text()
        assert backups.pushed.read_text() == backups.ledger.read_text()
