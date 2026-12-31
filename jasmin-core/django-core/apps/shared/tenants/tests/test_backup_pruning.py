"""The nightly backup run deletes the server's own expired backups.

Every backup stays for 30 days, then the last of each ISO week until it is a
year old, and the newest of each kind at any age. These tests run the section
"Local retention" of ``backups/backup.sh`` under ``sh`` over real files, on the
stubbed day 2026-06-03.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

BACKUP_SH = Path(__file__).resolve().parents[6] / "backups" / "backup.sh"

_HARNESS = """set -eu
BACKUP_DIR="$1"
@SECTION@
status=0
prune_local_backups || status=$?
echo "prune=${status}"
"""

_DATE = """case "$*" in
    "-u +%Y%m%d") echo 20260603 ;;
    *) echo "Wed Jun  3 02:00:00 UTC 2026" ;;
esac
"""


def _dump(day: str, *, label: str = "", time: str = "020000") -> str:
    return f"jasmin_{label}{day}_{time}.sql.gz.gpg"


def _archive(day: str) -> str:
    return f"jasmin_media_{day}_020000.tar.gz.gpg"


@dataclass
class Backups:
    dir: Path
    bin: Path

    def add(self, *names: str) -> None:
        for name in names:
            (self.dir / name).write_text("ciphertext")

    def left(self) -> set[str]:
        return {path.name for path in self.dir.iterdir()}

    def stub(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def prune(self) -> subprocess.CompletedProcess[str]:
        script = BACKUP_SH.read_text()
        section = script[
            script.index("# ── Local retention") : script.index(
                "# ── Off-host retention"
            )
        ]
        return subprocess.run(
            [
                "sh",
                "-c",
                _HARNESS.replace("@SECTION@", section),
                "sh",
                str(self.dir),
            ],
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
def backups(tmp_path: Path) -> Backups:
    if not BACKUP_SH.is_file():
        pytest.skip("backups/backup.sh is not in this checkout")
    backups = Backups(dir=tmp_path / "backups", bin=tmp_path / "bin")
    backups.dir.mkdir()
    backups.bin.mkdir()
    backups.stub("date", _DATE)
    return backups


class TestLocalRetention:
    def test_every_backup_of_the_last_30_days_stays(self, backups):
        names = {
            *(_dump(f"202605{day:02d}") for day in range(4, 32)),
            *(_dump(f"2026060{day}") for day in range(1, 4)),
            _dump("20260504", label="predeploy_", time="150000"),
        }
        backups.add(*names)

        result = backups.prune()

        assert "prune=0" in result.stdout, result.stderr
        assert backups.left() == names

    def test_after_30_days_the_last_backup_of_each_iso_week_stays(self, backups):
        # Monday to Sunday of one week, and the Monday after it.
        week = [f"202604{day:02d}" for day in range(6, 13)]
        backups.add(*(_dump(day) for day in [*week, "20260413"]))

        result = backups.prune()

        assert "prune=0" in result.stdout, result.stderr
        assert backups.left() == {_dump("20260412"), _dump("20260413")}

    def test_an_iso_week_across_the_new_year_is_one_week(self, backups):
        # 2025-12-29 is the Monday of the week that ends on 2026-01-04.
        backups.add(_dump("20251229"), _dump("20260104"), _dump("20260105"))

        backups.prune()

        assert backups.left() == {_dump("20260104"), _dump("20260105")}

    def test_a_predeploy_dump_competes_with_the_nightly_ones_of_its_week(self, backups):
        nightly = _dump("20260406")
        predeploy = _dump("20260406", label="predeploy_", time="140000")
        backups.add(nightly, predeploy)

        backups.prune()

        assert backups.left() == {predeploy}

    def test_a_backup_goes_once_it_is_more_than_a_year_old(self, backups):
        a_year_old = _dump("20250603")
        today = _dump("20260603")
        backups.add(
            _dump("20250602"), _dump("20240101"), _dump("20150101"), a_year_old, today
        )

        backups.prune()

        assert backups.left() == {a_year_old, today}

    def test_the_newest_of_each_kind_stays_at_any_age(self, backups):
        # Backups have failed for more than a year: these are the last ones.
        backups.add(
            _dump("20250101"),
            _dump("20250102"),
            _archive("20241230"),
            _archive("20241231"),
        )

        backups.prune()

        assert backups.left() == {_dump("20250102"), _archive("20241231")}

    def test_dumps_and_archives_are_thinned_apart(self, backups):
        backups.add(
            _dump("20260407"),
            _dump("20260408"),
            _archive("20260406"),
            _archive("20260407"),
        )

        backups.prune()

        assert backups.left() == {_dump("20260408"), _archive("20260407")}

    def test_nothing_else_in_the_directory_is_touched(self, backups):
        others = {
            "README.md",
            "restore.sh",
            "rclone.conf",
            "gdpr-deletion-ledger.jsonl",
            "gdpr-deletion-ledger.jsonl.gpg",
            "jasmin_before_the_move.sql.gz.gpg",
            "jasmin_20200101.sql.gz.gpg",
            "20200101_020000.sql.gz.gpg",
            f"{_dump('20200101')}.partial",
        }
        backups.add(*others, _dump("20260603"))
        for folder in ("logs", "off-host"):
            (backups.dir / folder).mkdir()
            (backups.dir / folder / _dump("20200101")).write_text("ciphertext")

        result = backups.prune()

        assert "prune=0" in result.stdout, result.stderr
        assert backups.left() == {*others, _dump("20260603"), "logs", "off-host"}
        assert (backups.dir / "logs" / _dump("20200101")).exists()
        assert (backups.dir / "off-host" / _dump("20200101")).exists()

    def test_an_already_thinned_set_loses_nothing_more(self, backups):
        backups.add(*(_dump(f"202604{day:02d}") for day in range(1, 31)))
        backups.prune()
        thinned = backups.left()

        backups.prune()

        assert len(thinned) == 5
        assert backups.left() == thinned

    def test_an_empty_directory_is_no_failure(self, backups):
        result = backups.prune()

        assert "prune=0" in result.stdout, result.stderr

    def test_a_listing_that_fails_deletes_nothing_and_is_reported(self, backups):
        backups.add(_dump("20200101"), _dump("20260603"))
        backups.stub("find", f"echo {backups.dir}/{_dump('20200101')}\nexit 1\n")

        result = backups.prune()

        assert "prune=1" in result.stdout
        assert "none deleted" in result.stderr
        assert backups.left() == {_dump("20200101"), _dump("20260603")}

    def test_a_deletion_that_fails_is_reported_and_the_rest_still_go(self, backups):
        backups.add(_dump("20200101"), _dump("20200102"), _dump("20260603"))
        backups.stub(
            "rm", 'case "$*" in *20200101*) exit 1 ;; esac\nexec /bin/rm "$@"\n'
        )

        result = backups.prune()

        assert "prune=1" in result.stdout
        assert backups.left() == {_dump("20200101"), _dump("20260603")}
