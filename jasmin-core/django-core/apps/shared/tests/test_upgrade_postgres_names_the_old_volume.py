"""``upgrade_postgres.sh --check`` names the data volume an upgrade left behind.

deploy.sh and rollback.sh run the check every time, so the full copy of the
database in the old volume isn't forgotten. The check names it only while the
postgres service runs the major the compose file names: before the upgrade, and
on the way back from a newer major, the other volume holds the live data. It
runs here against a ``docker`` stub.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
UPGRADE_SH = REPO_ROOT / "scripts" / "upgrade_postgres.sh"

# A checkout on Postgres 18. The environment says which volumes the server has,
# whether the 18 one holds the finished copy (COPIED, an exit status) and which
# major the postgres container runs.
_DOCKER = """#!/bin/sh
case "$*" in
    "compose config --images") echo "postgres:18-alpine" ;;
    "compose config --volumes") echo "postgres_data_18" ;;
    "compose config") echo "name: jasmin-platform" ;;
    "volume ls -q") printf '%s\\n' $VOLUMES ;;
    "run "*"-f /v/.jasmin-data-copied") exit "$COPIED" ;;
    "ps -a -q "*) echo "0123456789ab" ;;
    "inspect -f "*) echo "PG_MAJOR=$PG_MAJOR" ;;
esac
exit 0
"""

BEFORE = "jasmin-platform_postgres_data"
CURRENT = "jasmin-platform_postgres_data_18"
NEWER = "jasmin-platform_postgres_data_19"


def _check(
    tmp_path: Path, *volumes: str, major: str, copied: bool
) -> subprocess.CompletedProcess[str]:
    if not UPGRADE_SH.is_file():
        pytest.skip("scripts/upgrade_postgres.sh is not in this checkout")
    script = tmp_path / "server" / "scripts" / "upgrade_postgres.sh"
    script.parent.mkdir(parents=True)
    script.write_text(UPGRADE_SH.read_text(encoding="utf-8"), encoding="utf-8")
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir()
    docker.write_text(_DOCKER, encoding="utf-8")
    docker.chmod(0o755)
    return subprocess.run(
        ["bash", str(script), "--check"],
        env={
            **os.environ,
            "PATH": f"{docker.parent}{os.pathsep}{os.environ['PATH']}",
            "VOLUMES": " ".join(volumes),
            "PG_MAJOR": major,
            "COPIED": "0" if copied else "1",
        },
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )


def test_the_volume_from_before_the_upgrade_is_named(tmp_path: Path) -> None:
    result = _check(tmp_path, BEFORE, CURRENT, major="18", copied=True)

    assert result.returncode == 0, result.stderr
    assert f"docker volume rm {BEFORE} " in result.stdout
    assert CURRENT not in result.stdout


@pytest.mark.parametrize(
    ("volumes", "major"),
    [
        pytest.param((CURRENT,), "18", id="no-other-volume"),
        pytest.param((CURRENT, NEWER), "19", id="a-newer-major-is-live"),
    ],
)
def test_no_volume_is_named_without_one_to_remove(
    tmp_path: Path, volumes: tuple[str, ...], major: str
) -> None:
    result = _check(tmp_path, *volumes, major=major, copied=True)

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


def test_a_volume_not_yet_copied_is_never_named_for_removal(tmp_path: Path) -> None:
    result = _check(tmp_path, BEFORE, CURRENT, major="15", copied=False)

    assert result.returncode == 1
    assert "./scripts/upgrade_postgres.sh first" in result.stderr
    assert "docker volume rm" not in result.stdout + result.stderr
