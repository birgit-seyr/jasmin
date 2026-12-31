"""The backup container takes no start-up dump of a database without a tenant.

A new host's database, or a rebuilt one's before its restore, holds no tenant.
Its dump would go off-host under a newer name than every real one, so the
start-up pass of ``backups/backup.sh`` leaves it out and still starts cron. The
nightly run and the pre-deploy snapshot dump whatever the database holds.

These tests run the script's ledger section, which lists the tenants, and its
dispatch under ``sh``, with ``psql`` and ``crond`` stubbed on the PATH and the
backup steps replaced by functions that record their run.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

BACKUP_SH = Path(__file__).resolve().parents[6] / "backups" / "backup.sh"
# Where the script writes its schedule. The copy under test writes a file of
# the test's own.
CRONTAB_IN_IMAGE = "/etc/crontabs/root"

# No recent backup is found, so the start-up pass decides on the tenants alone.
_HARNESS = """set -eu
BACKUP_DIR="$1"
shift
DB_HOST=postgres DB_PORT=5432 DB_USER=backup DB_NAME=jasmin
SCHEDULE="0 2 * * *"
SELF=/usr/local/bin/backup.sh
RCLONE_REMOTE=""
OFFSITE_FAILED=0
LEDGER_FAILED=0
APP_LOG_FAILED=0
PRUNE_FAILED=0
@LEDGER_SECTION@
ran() { echo "$1" >> "${BACKUP_DIR}/ran"; }
wait_for_db() { :; }
recent_backup() { return 1; }
do_backup() { ran "dump${1:+ $1}"; }
do_media_backup() { ran media; }
export_gdpr_ledger() { ran ledger; }
copy_app_log() { ran "app log"; }
push_app_log() { ran "app log push"; }
prune_local_backups() { ran prune; }
report_to_monitor() { ran heartbeat; }
@DISPATCH@"""

# Prints the tenant schemas the file ``tenants`` holds, or fails like a
# database the backend has not migrated while ``tenants.fails`` exists.
_PSQL = """bin=$(dirname "$0")
cat > /dev/null
if [ -f "$bin/tenants.fails" ]; then
    echo 'ERROR:  relation "public.tenants_tenant" does not exist' >&2
    exit 3
fi
cat "$bin/tenants"
"""


def _harness(crontab: Path) -> str:
    script = BACKUP_SH.read_text()
    ledger_section = script[
        script.index("# ── GDPR deletion ledger") : script.index("# ── Media backup")
    ]
    dispatch = script[script.index('case "${1:-scheduled}" in') :]
    assert CRONTAB_IN_IMAGE in dispatch
    return _HARNESS.replace("@LEDGER_SECTION@", ledger_section).replace(
        "@DISPATCH@", dispatch.replace(CRONTAB_IN_IMAGE, str(crontab))
    )


@dataclass
class Backup:
    dir: Path
    bin: Path
    crontab: Path

    def set_tenants(self, *schemas: str) -> None:
        (self.bin / "tenants").write_text("".join(f"{schema}\n" for schema in schemas))

    def fail_the_tenant_list(self) -> None:
        (self.bin / "tenants.fails").touch()

    def ran(self) -> list[str]:
        record = self.dir / "ran"
        return record.read_text().splitlines() if record.exists() else []

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", "-c", _harness(self.crontab), "sh", str(self.dir), *args],
            env={
                **os.environ,
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "LC_ALL": "C",
            },
            capture_output=True,
            text=True,
            timeout=60,
        )


@pytest.fixture
def backup(tmp_path: Path) -> Backup:
    if not BACKUP_SH.is_file():
        pytest.skip("backups/backup.sh is not in this checkout")
    backup = Backup(
        dir=tmp_path / "backups", bin=tmp_path / "bin", crontab=tmp_path / "crontab"
    )
    backup.dir.mkdir()
    backup.bin.mkdir()
    for name, body in (("psql", _PSQL), ("crond", "exit 0\n")):
        stub = backup.bin / name
        stub.write_text("#!/bin/sh\n" + body)
        stub.chmod(0o755)
    backup.set_tenants()
    return backup


class TestStartupDump:
    def test_a_database_with_a_tenant_is_dumped(self, backup):
        backup.set_tenants("farm")

        result = backup.run("scheduled")

        assert result.returncode == 0, result.stderr
        assert "dump" in backup.ran()

    def test_a_database_without_a_tenant_is_not_dumped(self, backup):
        result = backup.run("scheduled")

        assert result.returncode == 0, result.stderr
        assert "dump" not in backup.ran()
        assert "ledger" in backup.ran()
        assert "holds no tenant yet" in result.stdout
        assert "startup backup FAILED" not in result.stderr
        # Cron still starts, with the nightly run and the ledger export.
        nightly, ledger = backup.crontab.read_text().splitlines()
        assert nightly.startswith("0 2 * * * /usr/local/bin/backup.sh now ")
        assert ledger.startswith("*/10 * * * * /usr/local/bin/backup.sh ledger ")

    def test_tenants_that_cannot_be_listed_mean_no_dump(self, backup):
        backup.fail_the_tenant_list()

        result = backup.run("scheduled")

        assert result.returncode == 0, result.stderr
        assert "dump" not in backup.ran()
        assert "cannot list the tenants" in result.stderr
        assert "startup backup FAILED" not in result.stderr
        # No "up" for a pass that could not tell whether a dump was due.
        assert "heartbeat" not in backup.ran()
        assert len(backup.crontab.read_text().splitlines()) == 2

    def test_a_start_up_dump_is_reported_to_the_monitor(self, backup):
        backup.set_tenants("farm")

        backup.run("scheduled")

        assert backup.ran() == ["dump", "media", "ledger", "heartbeat"]

    def test_the_nightly_run_dumps_a_database_without_a_tenant(self, backup):
        result = backup.run("now")

        assert result.returncode == 0, result.stderr
        assert "dump" in backup.ran()

    def test_the_nightly_run_copies_the_app_log_and_prunes_before_the_dump(
        self, backup
    ):
        result = backup.run("now")

        assert result.returncode == 0, result.stderr
        assert backup.ran() == [
            "app log",
            "prune",
            "dump",
            "app log push",
            "media",
            "ledger",
            "heartbeat",
        ]

    def test_the_predeploy_snapshot_is_taken_without_a_tenant(self, backup):
        result = backup.run("predeploy")

        assert result.returncode == 0, result.stderr
        assert backup.ran() == ["dump predeploy"]
