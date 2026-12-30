"""The nightly backup run deletes the off-host backups older than a year.

These tests run the section "Off-host retention" of ``backups/backup.sh`` under
``sh``, with ``rclone`` and ``date`` stubbed on the PATH: the stubbed day is
2026-04-06, so the oldest day kept is 2025-04-06.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

BACKUP_SH = Path(__file__).resolve().parents[6] / "backups" / "backup.sh"
REMOTE = "storagebox:jasmin-backups"

_HARNESS = """set -eu
DB_NAME="jasmin"
RCLONE_REMOTE="$1"
OFFSITE_FAILED="$2"
@SECTION@
status=0
prune_offsite_backups || status=$?
echo "prune=${status}"
"""

# The ``-d`` forms are busybox's, for the oldest day kept and for a week ago:
# 365 and 7 days before noon on 2026-04-06. Any other number of days gets no
# answer.
_DATE = """#!/bin/sh
case "$*" in
    "-u +%s") echo 1775476800 ;;
    "-u -d @1743940800 +%Y%m%d") echo 20250406 ;;
    "-u -d @1774872000 +%Y%m%d") echo 20260330 ;;
    *-d*) exit 1 ;;
    *) echo "Mon Apr  6 12:00:00 UTC 2026" ;;
esac
"""

# Lists ``remote``; without that file the listing fails, and with
# ``delete.fails`` every deletion does.
_RCLONE = """#!/bin/sh
bin=$(dirname "$0")
echo "$*" >> "$bin/calls"
case "$1" in
    lsf) cat "$bin/remote" ;;
    deletefile) [ ! -f "$bin/delete.fails" ] ;;
esac
"""


@pytest.fixture
def stubs(tmp_path: Path) -> Path:
    if not BACKUP_SH.is_file():
        pytest.skip("backups/backup.sh is not in this checkout")
    for name, body in (("date", _DATE), ("rclone", _RCLONE)):
        stub = tmp_path / name
        stub.write_text(body)
        stub.chmod(0o755)
    return tmp_path


def _run(
    stubs: Path, *, remote: str = REMOTE, offsite_failed: str = "0"
) -> subprocess.CompletedProcess[str]:
    script = BACKUP_SH.read_text()
    section = script[
        script.index("# ── Off-host retention") : script.index("# ── App log copy")
    ]
    return subprocess.run(
        [
            "sh",
            "-c",
            _HARNESS.replace("@SECTION@", section),
            "sh",
            remote,
            offsite_failed,
        ],
        env={
            **os.environ,
            "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
            "LC_ALL": "C",
        },
        capture_output=True,
        text=True,
        timeout=60,
    )


def _calls(stubs: Path) -> list[str]:
    record = stubs / "calls"
    return record.read_text().splitlines() if record.exists() else []


def _deleted(stubs: Path) -> list[str]:
    prefix = f"deletefile {REMOTE}/"
    return [
        call.removeprefix(prefix) for call in _calls(stubs) if call.startswith(prefix)
    ]


class TestOffsiteRetention:
    def test_dumps_and_archives_older_than_a_year_go(self, stubs):
        (stubs / "remote").write_text(
            "jasmin_20250405_020000.sql.gz.gpg\n"
            "jasmin_20250406_020000.sql.gz.gpg\n"
            "jasmin_20260330_020000.sql.gz.gpg\n"
            "jasmin_media_20250405_020000.tar.gz.gpg\n"
            "jasmin_media_20260330_020000.tar.gz.gpg\n"
            "jasmin_predeploy_20250101_120000.sql.gz.gpg\n"
        )

        result = _run(stubs)

        assert "prune=0" in result.stdout, result.stderr
        assert _deleted(stubs) == [
            "jasmin_20250405_020000.sql.gz.gpg",
            "jasmin_predeploy_20250101_120000.sql.gz.gpg",
            "jasmin_media_20250405_020000.tar.gz.gpg",
        ]

    def test_only_this_databases_backups_are_listed(self, stubs):
        (stubs / "remote").write_text("")

        _run(stubs)

        assert _calls(stubs) == [
            "lsf --files-only --include jasmin_*.sql.gz.gpg "
            f"--include jasmin_*.tar.gz.gpg {REMOTE}"
        ]

    def test_a_name_without_a_timestamp_stays(self, stubs):
        (stubs / "remote").write_text(
            "jasmin_before_the_move.sql.gz.gpg\njasmin_20240101.sql.gz.gpg\n"
            "jasmin_20260330_020000.sql.gz.gpg\n"
        )

        result = _run(stubs)

        assert "prune=0" in result.stdout, result.stderr
        assert _deleted(stubs) == []

    def test_a_database_whose_name_starts_the_same_keeps_its_backups(self, stubs):
        (stubs / "remote").write_text(
            "jasmin_farm_20240101_020000.sql.gz.gpg\n"
            "jasmin_20260330_020000.sql.gz.gpg\n"
        )

        result = _run(stubs)

        assert "prune=0" in result.stdout, result.stderr
        assert _deleted(stubs) == []

    def test_the_last_media_archives_stay_when_no_newer_one_exists(self, stubs):
        (stubs / "remote").write_text(
            "jasmin_20240101_020000.sql.gz.gpg\n"
            "jasmin_20260330_020000.sql.gz.gpg\n"
            "jasmin_media_20240101_020000.tar.gz.gpg\n"
        )

        result = _run(stubs)

        assert "prune=1" in result.stdout
        assert "holds no *.tar.gz.gpg between" in result.stderr
        assert _deleted(stubs) == ["jasmin_20240101_020000.sql.gz.gpg"]

    def test_nothing_goes_when_every_recent_backup_is_under_a_week_old(self, stubs):
        """A clock more than a year ahead makes every real backup look old."""
        (stubs / "remote").write_text(
            "jasmin_20250401_020000.sql.gz.gpg\n"
            "jasmin_20250402_020000.sql.gz.gpg\n"
            "jasmin_20260331_020000.sql.gz.gpg\n"
            "jasmin_20260405_020000.sql.gz.gpg\n"
            "jasmin_20260406_020000.sql.gz.gpg\n"
        )

        result = _run(stubs)

        assert "prune=1" in result.stdout
        assert _deleted(stubs) == []

    def test_nothing_goes_while_the_remote_takes_no_new_backup(self, stubs):
        (stubs / "remote").write_text("jasmin_20200101_020000.sql.gz.gpg\n")

        result = _run(stubs, offsite_failed="1")

        assert "prune=0" in result.stdout, result.stderr
        assert _calls(stubs) == []

    def test_without_a_remote_nothing_is_called(self, stubs):
        result = _run(stubs, remote="")

        assert "prune=0" in result.stdout, result.stderr
        assert _calls(stubs) == []

    def test_a_listing_that_fails_is_reported(self, stubs):
        result = _run(stubs)

        assert "prune=1" in result.stdout
        assert "did not delete every backup older than a year" in result.stderr

    def test_a_deletion_that_fails_is_reported_and_the_rest_still_go(self, stubs):
        (stubs / "remote").write_text(
            "jasmin_20240101_020000.sql.gz.gpg\njasmin_20240102_020000.sql.gz.gpg\n"
            "jasmin_20260330_020000.sql.gz.gpg\n"
        )
        (stubs / "delete.fails").touch()

        result = _run(stubs)

        assert "prune=1" in result.stdout
        assert len(_deleted(stubs)) == 2

    def test_the_nightly_run_prunes_after_its_pushes(self):
        if not BACKUP_SH.is_file():
            pytest.skip("backups/backup.sh is not in this checkout")
        script = BACKUP_SH.read_text()
        nightly = script[script.index("    now)") : script.index("    ledger)")]

        assert (
            nightly.index("do_backup")
            < nightly.index("do_media_backup")
            < nightly.index("prune_offsite_backups || OFFSITE_FAILED=1")
            < nightly.index("report_to_monitor")
        )
