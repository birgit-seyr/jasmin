"""``rollback.sh`` goes on after a container of the earlier release fails to
start.

Once the tag the services run points at the earlier release, ``docker compose
up`` recreates backend, frontend and backup and then waits for a healthy backend
before it starts huey. When that fails, the gateway still has to be recreated,
or nginx keeps the addresses of the containers that are gone, and the readiness
probe still has to say what the stack serves. The script then reports that the
switch did not finish and exits 1. It runs here against stubs that record every
``docker`` call.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
ROLLBACK_SH = REPO_ROOT / "scripts" / "rollback.sh"
RELEASE = "20260401-101500-abc1234"

# A server that keeps the release and whose database has applied nothing the
# release doesn't know. Starting the containers fails with UP_STATUS.
_DOCKER = """#!/bin/sh
echo "docker $*" >> "$CALLS"
case "$*" in
    "compose config --images")
        printf 'jasmin/backend:latest\\njasmin/backup:latest\\njasmin/frontend:latest\\n' ;;
    "compose up -d --no-build backend huey frontend backup") exit "${UP_STATUS:-0}" ;;
esac
exit 0
"""
_SUCCEEDS = "#!/bin/sh\nexit 0\n"
_CURL = "#!/bin/sh\nprintf 200\n"
_GIT = "#!/bin/sh\necho abc1234\n"

START = "docker compose up -d --no-build backend huey frontend backup"
GATEWAY = "docker compose up -d --no-build --no-deps --force-recreate gateway"


def _executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _rollback(tmp_path: Path, **environment: str):
    """Run rollback.sh in a stubbed server, the switch confirmed; returns the
    result and the calls."""
    if not ROLLBACK_SH.is_file():
        pytest.skip("scripts/rollback.sh is not in this checkout")
    root = tmp_path / "server"
    _executable(
        root / "scripts" / "rollback.sh", ROLLBACK_SH.read_text(encoding="utf-8")
    )
    _executable(root / "scripts" / "upgrade_postgres.sh", _SUCCEEDS)
    (root / ".env").write_text("FRONTEND_DOMAIN=farm.example\n", encoding="utf-8")
    (root / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    _executable(bin_dir / "docker", _DOCKER)
    _executable(bin_dir / "curl", _CURL)
    _executable(bin_dir / "git", _GIT)
    # flock, which a Mac lacks, takes the deploy lock before any check runs.
    _executable(bin_dir / "flock", _SUCCEEDS)
    calls = tmp_path / "calls.log"
    calls.touch()

    result = subprocess.run(
        ["bash", "scripts/rollback.sh", RELEASE],
        cwd=root,
        input="y\n",
        env={
            **{key: value for key, value in os.environ.items() if key != "UP_STATUS"},
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(calls),
            **environment,
        },
        capture_output=True,
        encoding="utf-8",
        timeout=120,
    )
    return result, calls.read_text(encoding="utf-8").splitlines()


def test_a_start_that_fails_still_recreates_the_gateway_and_probes(
    tmp_path: Path,
) -> None:
    result, calls = _rollback(tmp_path, UP_STATUS="1")

    assert result.returncode == 1
    assert calls.index(START) < calls.index(GATEWAY)
    assert "/health/ready/ -> HTTP 200" in result.stdout
    assert "did NOT finish" in result.stderr
    assert f"./scripts/rollback.sh {RELEASE}" in result.stderr
    assert "✅ Running" not in result.stdout


def test_a_clean_switch_ends_with_the_release_running(tmp_path: Path) -> None:
    result, calls = _rollback(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert f"✅ Running {RELEASE}" in result.stdout
    assert "did NOT finish" not in result.stderr
    assert calls.index(START) < calls.index(GATEWAY)
