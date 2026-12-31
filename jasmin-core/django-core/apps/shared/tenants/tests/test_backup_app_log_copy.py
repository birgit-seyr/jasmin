"""The nightly backup run keeps an encrypted copy of each finished day of the app's log.

In production backend and huey write their log lines to one file per UTC day on
the logs volume. ``backups/backup.sh`` encrypts every finished day into
``<backups>/logs``, removes the plaintext once the copy unpacks to the same
bytes, pushes the copies off-host and deletes them after a year.

These tests run the script's app-log section under ``sh``, with gpg replaced by
functions that pass the data through, and ``rclone`` and ``date`` stubbed on the
PATH: the stubbed day is 2026-04-06, whatever the real clock says. ``find``
reads real file times, so a file's age is set from its own modification time.
"""

from __future__ import annotations

import gzip
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from core.day_log_file import DAY_FILE_FULL

BACKUP_SH = Path(__file__).resolve().parents[6] / "backups" / "backup.sh"
REMOTE = "storagebox:jasmin-backups"
DAY = 86400

# gpg passes the data through. ``gpg.cuts`` writes a copy the disk cut short.
_HARNESS = """set -eu
BACKUP_DIR="$1"
APP_LOG_DIR="$2"
RCLONE_REMOTE="$3"
encrypt_gpg() {
    if [ -f "${BACKUP_DIR}/gpg.cuts" ]; then
        head -c 5 > "$1"
    else
        cat > "$1"
    fi
}
decrypt_gpg() { cat "$1"; }
@SECTION@
status=0
copy_app_log || status=$?
echo "copy=${status}"
status=0
push_app_log || status=$?
echo "push=${status}"
"""

_HEARTBEAT_HARNESS = """set -eu
KUMA_PUSH_BACKUP_URL="http://uptime-kuma:3001/api/push/token?status=up"
LEDGER_FAILED="$1"
OFFSITE_FAILED="$2"
APP_LOG_FAILED="$3"
PRUNE_FAILED="$4"
@HEARTBEAT@
report_to_monitor
"""

# The third form is busybox's, for the oldest day kept: 363 days before noon on
# 2026-04-06. Any other number of days gets no answer.
_DATE = """case "$*" in
    "-u +%Y%m%d") echo 20260406 ;;
    "-u +%s") echo 1775476800 ;;
    "-u -d @1744113600 +%Y%m%d") echo 20250408 ;;
    *-d*) exit 1 ;;
    *) echo "Mon Apr  6 12:00:00 UTC 2026" ;;
esac
"""

_RECORDS_ITS_CALL = """bin=$(dirname "$0")
echo "$*" >> "$bin/$(basename "$0").calls"
[ ! -f "$bin/$(basename "$0").fails" ]
"""

# ``rclone.remote`` lists what the remote holds; without it nothing was ever
# pushed there, which rclone's listing answers with exit code 3.
_RCLONE = (
    _RECORDS_ITS_CALL.rstrip()
    + """ || exit 1
[ "$1" = "lsf" ] || exit 0
[ -f "$bin/rclone.remote" ] || exit 3
cat "$bin/rclone.remote"
"""
)


def _between(start: str, end: str) -> str:
    script = BACKUP_SH.read_text()
    return script[script.index(start) : script.index(end)]


@dataclass
class Backup:
    dir: Path
    logs: Path
    bin: Path

    @property
    def copies(self) -> Path:
        return self.dir / "logs"

    def day_file(self, day: str, text: str = "login.success user=1\n") -> Path:
        path = self.logs / f"app_{day}.log"
        path.write_text(text)
        return path

    def copy(self, day: str) -> Path:
        return self.copies / f"app_{day}.log.gz.gpg"

    def existing_copy(self, day: str, text: str, days_old: int = 0) -> Path:
        self.copies.mkdir(exist_ok=True)
        path = self.copy(day)
        path.write_bytes(gzip.compress(text.encode()))
        modified = path.stat().st_mtime - days_old * DAY
        os.utime(path, (modified, modified))
        return path

    def calls(self, name: str) -> list[str]:
        record = self.bin / f"{name}.calls"
        return record.read_text().splitlines() if record.exists() else []

    def run(self, remote: str = "") -> subprocess.CompletedProcess[str]:
        harness = _HARNESS.replace(
            "@SECTION@", _between("# ── App log copy", "# ── Scheduled startup")
        )
        return subprocess.run(
            ["sh", "-c", harness, "sh", str(self.dir), str(self.logs), remote],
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
        dir=tmp_path / "backups", logs=tmp_path / "logs", bin=tmp_path / "bin"
    )
    for directory in (backup.dir, backup.logs, backup.bin):
        directory.mkdir()
    for name, body in (
        ("date", _DATE),
        ("rclone", _RCLONE),
        ("wget", _RECORDS_ITS_CALL),
    ):
        stub = backup.bin / name
        stub.write_text("#!/bin/sh\n" + body)
        stub.chmod(0o755)
    return backup


class TestAppLogCopy:
    def test_a_finished_day_is_copied_and_its_file_removed(self, backup):
        day_file = backup.day_file("20260405", "login.success user=1\npii.read\n")
        backup.day_file("20260406")

        result = backup.run()

        assert "copy=0" in result.stdout, result.stderr
        assert not day_file.exists()
        assert gzip.decompress(backup.copy("20260405").read_bytes()) == (
            b"login.success user=1\npii.read\n"
        )

    def test_the_file_of_today_stays(self, backup):
        today = backup.day_file("20260406")

        result = backup.run()

        assert "copy=0" in result.stdout, result.stderr
        assert today.exists()
        assert not backup.copy("20260406").exists()

    def test_every_missed_day_is_copied_in_one_run(self, backup):
        for day in ("20260402", "20260403", "20260405"):
            backup.day_file(day, f"lines of {day}\n")
        backup.day_file("20260406")

        result = backup.run()

        assert "copy=0" in result.stdout, result.stderr
        assert sorted(path.name for path in backup.copies.iterdir()) == [
            "app_20260402.log.gz.gpg",
            "app_20260403.log.gz.gpg",
            "app_20260405.log.gz.gpg",
        ]
        assert [path.name for path in backup.logs.iterdir()] == ["app_20260406.log"]

    def test_a_copy_that_does_not_unpack_to_the_file_is_discarded(self, backup):
        day_file = backup.day_file("20260405")
        backup.day_file("20260406")
        (backup.dir / "gpg.cuts").touch()

        result = backup.run()

        assert "copy=1" in result.stdout
        assert day_file.exists()
        assert list(backup.copies.iterdir()) == []
        assert "cannot copy the app log of 20260405" in result.stderr

    def test_a_copy_a_killed_run_left_only_removes_the_file(self, backup):
        day_file = backup.day_file("20260405", "the same lines\n")
        copy = backup.existing_copy("20260405", "the same lines\n")
        before = copy.read_bytes()
        backup.day_file("20260406")

        result = backup.run()

        assert "copy=0" in result.stdout, result.stderr
        assert not day_file.exists()
        assert copy.read_bytes() == before

    def test_a_copy_of_other_lines_is_never_replaced(self, backup):
        day_file = backup.day_file("20260405", "the lines on the volume\n")
        copy = backup.existing_copy("20260405", "other lines\n")
        backup.day_file("20260406")

        result = backup.run()

        assert "copy=1" in result.stdout
        assert day_file.exists()
        assert gzip.decompress(copy.read_bytes()) == b"other lines\n"
        assert "both stay" in result.stderr
        assert "app_20260405_1.log.gz.gpg" in result.stderr

    def test_a_copy_is_deleted_before_its_day_is_a_year_old(self, backup):
        """By the day in the name: a day copied late is no younger for it."""
        old = backup.existing_copy("20250407", "copied late\n")
        renamed = backup.existing_copy("20250407_1", "moved aside\n")
        kept = backup.existing_copy("20250408", "kept\n", days_old=400)
        backup.day_file("20260406")

        result = backup.run()

        assert "copy=0" in result.stdout, result.stderr
        assert not old.exists()
        assert not renamed.exists()
        assert kept.exists()

    def test_a_volume_the_app_writes_nothing_to_fails_the_copy(self, backup):
        backup.existing_copy("20260403", "the last day written\n", days_old=2)

        result = backup.run()

        assert "copy=1" in result.stdout
        assert "write no app log" in result.stderr

    def test_a_run_right_after_midnight_does_not_miss_the_file_of_today(self, backup):
        backup.day_file("20260405")

        result = backup.run()

        assert "copy=0" in result.stdout, result.stderr
        assert backup.copy("20260405").exists()

    def test_a_day_that_reached_its_size_limit_is_copied_and_reported(self, backup):
        # Another process's traceback may still follow the mark.
        late_lines = "late line\n" * 40
        backup.day_file(
            "20260405", f"the last line that fit\n{DAY_FILE_FULL}\n{late_lines}"
        )
        backup.day_file("20260406")

        result = backup.run()

        assert "copy=1" in result.stdout
        assert backup.copy("20260405").exists()
        assert "reached its size limit" in result.stderr

    def test_a_partial_copy_a_killed_run_left_is_removed(self, backup):
        backup.copies.mkdir()
        partial = backup.copies / "app_20260404.log.gz.gpg.partial"
        partial.write_bytes(b"cut short")
        backup.day_file("20260406")

        result = backup.run()

        assert "copy=0" in result.stdout, result.stderr
        assert not partial.exists()

    def test_a_host_without_the_log_volume_has_nothing_to_copy(self, backup):
        backup.logs.rmdir()

        result = backup.run(REMOTE)

        assert "copy=0" in result.stdout, result.stderr
        assert "push=0" in result.stdout
        assert not backup.copies.exists()
        assert backup.calls("rclone") == []


class TestAppLogPush:
    def test_nothing_is_pushed_without_a_remote(self, backup):
        backup.day_file("20260405")
        backup.day_file("20260406")

        result = backup.run()

        assert "push=0" in result.stdout, result.stderr
        assert backup.calls("rclone") == []

    def test_the_copies_go_below_logs_and_only_there_is_anything_deleted(self, backup):
        backup.day_file("20260405")
        backup.day_file("20260406")
        (backup.bin / "rclone.remote").write_text(
            "app_20250407.log.gz.gpg\n"
            "app_20250407_1.log.gz.gpg\n"
            "app_20250408.log.gz.gpg\n"
            "app_20260405.log.gz.gpg\n"
        )

        result = backup.run(REMOTE)

        assert "push=0" in result.stdout, result.stderr
        assert backup.calls("rclone") == [
            f"copy --include app_*.log.gz.gpg {backup.copies} {REMOTE}/logs",
            f"lsf --files-only --include app_*.log.gz.gpg {REMOTE}/logs",
            f"deletefile {REMOTE}/logs/app_20250407.log.gz.gpg",
            f"deletefile {REMOTE}/logs/app_20250407_1.log.gz.gpg",
        ]

    def test_a_remote_without_a_copy_yet_is_no_failure(self, backup):
        backup.day_file("20260406")

        result = backup.run(REMOTE)

        assert "push=0" in result.stdout, result.stderr
        assert not any("delete" in call for call in backup.calls("rclone"))

    def test_a_failed_push_fails_the_run_and_keeps_the_copies(self, backup):
        backup.day_file("20260405")
        backup.day_file("20260406")
        (backup.bin / "rclone.fails").touch()

        result = backup.run(REMOTE)

        assert "copy=0" in result.stdout, result.stderr
        assert "push=1" in result.stdout
        assert backup.copy("20260405").exists()
        # Nothing is deleted off-host after a copy that did not go through.
        assert len(backup.calls("rclone")) == 1


class TestHeartbeat:
    def _query(
        self, backup: Backup, ledger: int, offsite: int, app_log: int, prune: int = 0
    ) -> str:
        harness = _HEARTBEAT_HARNESS.replace(
            "@HEARTBEAT@", _between("report_to_monitor() {", "# ── DB backup")
        )
        result = subprocess.run(
            ["sh", "-c", harness, "sh", *map(str, (ledger, offsite, app_log, prune))],
            env={**os.environ, "PATH": f"{backup.bin}{os.pathsep}{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        (call,) = backup.calls("wget")
        return call.rsplit("?", 1)[1]

    def test_a_failed_app_log_copy_reports_down(self, backup):
        assert (
            self._query(backup, 0, 0, 1) == "status=down&msg=app%20log%20copy%20failed"
        )

    def test_a_failed_cleanup_reports_down(self, backup):
        assert self._query(backup, 0, 0, 0, prune=1) == (
            "status=down&msg=cleanup%20of%20old%20backups%20failed"
        )

    def test_a_run_without_a_failure_reports_up(self, backup):
        assert self._query(backup, 0, 0, 0) == "status=up&msg=OK"

    def test_a_failed_ledger_export_is_named_first(self, backup):
        assert self._query(backup, 1, 0, 1) == (
            "status=down&msg=GDPR%20ledger%20export%20failed"
        )
