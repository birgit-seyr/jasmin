"""``deploy.sh`` moves the tag the services run only after the migration trial,
the pre-deploy snapshot and the migrations of the live database.

Compose runs ``jasmin/<service>:${IMAGE_TAG:-latest}``. A build that landed on
that tag before the trial and the snapshot would leave it on an untried release
whenever one of them stops the deploy, and the next container started by hand
would migrate the live database with it. The migrations run before the switch,
so the release before keeps serving meanwhile, and goes on when one fails. The
script runs here against stubs that record every ``docker`` call with the
``IMAGE_TAG`` it saw.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
DEPLOY_SH = REPO_ROOT / "scripts" / "deploy.sh"

# A server whose postgres and backend run, with a certificate in place; with
# NO_POSTGRES set, one that has no database yet. Its database carries the mark
# of a restore while REPLAY_PENDING is set.
_DOCKER = """#!/bin/sh
echo "IMAGE_TAG=${IMAGE_TAG:-} docker $*" >> "$CALLS"
case "$*" in
    "compose config --images")
        printf 'jasmin/backend:latest\\njasmin/backup:latest\\n'
        printf 'jasmin/frontend:latest\\npostgres:18-alpine\\n'
        printf 'certbot/dns-linode:v5.12.1\\n' ;;
    *'-v db="$POSTGRES_DB"'*) [ -z "${REPLAY_PENDING:-}" ] || echo 1 ;;
    "compose ps -q postgres" | "compose ps -q --status running postgres")
        [ -n "${NO_POSTGRES:-}" ] || echo pg ;;
    "compose ps -aq backend" | "compose ps -q backend") echo be ;;
    inspect*State.Running*) echo true ;;
    inspect*Health.Status*) echo healthy ;;
    *"backup predeploy") exit "${SNAPSHOT_STATUS:-0}" ;;
    *"manage.py migrate_schemas --noinput") exit "${MIGRATE_STATUS:-0}" ;;
esac
exit 0
"""
_TRIAL = """#!/bin/sh
echo "migration_trial $*" >> "$CALLS"
exit "${TRIAL_STATUS:-0}"
"""
_SUCCEEDS = "#!/bin/sh\nexit 0\n"
_CURL = "#!/bin/sh\nprintf 200\n"


def _executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _deploy(
    tmp_path: Path,
    extra_env_lines: str = "",
    secrets: dict[str, str] | None = None,
    **environment: str,
):
    """Run deploy.sh in a stubbed server; returns the result and the calls.
    ``secrets`` replaces values of the .env, which are 40 characters long."""
    if not DEPLOY_SH.is_file():
        pytest.skip("scripts/deploy.sh is not in this checkout")
    script = DEPLOY_SH.read_text(encoding="utf-8")
    required = re.search(r'^REQUIRED="([^"]*)"', script, re.MULTILINE)
    assert required is not None
    root = tmp_path / "server"
    _executable(root / "scripts" / "deploy.sh", script)
    _executable(root / "scripts" / "upgrade_postgres.sh", _SUCCEEDS)
    _executable(root / "scripts" / "refresh_bunny_edge_ips.sh", _SUCCEEDS)
    _executable(root / "scripts" / "migration_trial.sh", _TRIAL)
    (root / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (root / "certbots").mkdir()
    (root / "certbots" / "linode.ini").write_text("", encoding="utf-8")
    values = dict.fromkeys(required.group(1).replace("\\", " ").split(), "x" * 40)
    values["COMPOSE_PROJECT_NAME"] = "jasmin-platform"
    values["FRONTEND_DOMAIN"] = "farm.example"
    values.update(secrets or {})
    env_file = root / ".env"
    env_file.write_text(
        "".join(f"{key}={value}\n" for key, value in values.items()) + extra_env_lines,
        encoding="utf-8",
    )
    env_file.chmod(0o644)
    bin_dir = tmp_path / "bin"
    _executable(bin_dir / "docker", _DOCKER)
    _executable(bin_dir / "curl", _CURL)
    # flock, which a Mac lacks, takes the deploy lock before any check runs.
    _executable(bin_dir / "flock", _SUCCEEDS)
    calls = tmp_path / "calls.log"
    calls.touch()

    result = subprocess.run(
        ["bash", "scripts/deploy.sh"],
        cwd=root,
        env={
            **{
                key: value
                for key, value in os.environ.items()
                if key not in {"ALLOW_SHORT_SECRETS", "REPLAY_PENDING"}
            },
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(calls),
            **environment,
        },
        capture_output=True,
        encoding="utf-8",
        timeout=120,
    )
    return result, calls.read_text(encoding="utf-8").splitlines()


def _position(calls: list[str], pattern: str) -> int:
    matches = [index for index, call in enumerate(calls) if re.search(pattern, call)]
    assert matches, f"no call matches {pattern!r} in:\n" + "\n".join(calls)
    return matches[0]


def _moves_the_running_tag(calls: list[str]) -> bool:
    return any(re.search(r"docker tag \S+ jasmin/\w+:latest$", call) for call in calls)


def test_the_running_tag_moves_after_trial_snapshot_and_migrations(
    tmp_path: Path,
) -> None:
    result, calls = _deploy(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    build = _position(calls, r"docker compose build")
    release = re.match(r"IMAGE_TAG=(\d{8}-\d{6}-\S+) ", calls[build])
    assert release is not None, calls[build]
    tag = release.group(1)
    trial = _position(calls, rf"^migration_trial jasmin/backend:{tag} pg$")
    snapshot = _position(
        calls, rf"^IMAGE_TAG={tag} docker compose run .* backup predeploy$"
    )
    # Past the entrypoint, whose collectstatic would replace the static files the
    # running release serves, and without touching the database's container.
    migrate = _position(
        calls,
        rf"^IMAGE_TAG={tag} docker compose run --rm --no-deps -T"
        r" --entrypoint python backend manage\.py migrate_schemas --noinput$",
    )
    switch = _position(
        calls, rf"docker tag jasmin/backend:{tag} jasmin/backend:latest$"
    )
    start = _position(calls, r"^IMAGE_TAG= docker compose up -d postgres ")
    assert build < trial < snapshot < migrate < switch < start
    for repository in ("backup", "frontend"):
        _position(
            calls, rf"docker tag jasmin/{repository}:{tag} jasmin/{repository}:latest$"
        )
    # The certificate is looked for in compose's certbot image, off the network.
    _position(
        calls,
        r"docker run --rm --network none .* --entrypoint test certbot/dns-linode:\S+ ",
    )
    assert not any("busybox" in call for call in calls)
    assert "DJANGO_SUPERUSER_PASSWORD" not in result.stdout


def test_a_leftover_first_password_is_named_without_its_value(tmp_path: Path) -> None:
    result, _calls = _deploy(
        tmp_path, extra_env_lines="DJANGO_SUPERUSER_PASSWORD=the-first-password\n"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "DJANGO_SUPERUSER_PASSWORD is still set" in result.stdout
    assert "the-first-password" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("failing", "message"),
    [
        ({"TRIAL_STATUS": "1"}, "migration trial FAILED"),
        ({"SNAPSHOT_STATUS": "1"}, "pre-deploy snapshot FAILED"),
        ({"MIGRATE_STATUS": "1"}, "the migrations FAILED on the live database"),
    ],
)
def test_a_failure_before_the_switch_leaves_the_running_tag_alone(
    tmp_path: Path, failing: dict[str, str], message: str
) -> None:
    result, calls = _deploy(tmp_path, **failing)

    assert result.returncode == 1
    assert message in result.stderr
    assert not _moves_the_running_tag(calls)
    assert not any("compose up" in call for call in calls)


def test_a_failed_trial_takes_no_snapshot(tmp_path: Path) -> None:
    _result, calls = _deploy(tmp_path, TRIAL_STATUS="1")

    _position(calls, r"^migration_trial ")
    assert not any("predeploy" in call for call in calls)


@pytest.mark.parametrize("failing", ["TRIAL_STATUS", "SNAPSHOT_STATUS"])
def test_a_failed_trial_or_snapshot_runs_no_migration(
    tmp_path: Path, failing: str
) -> None:
    _result, calls = _deploy(tmp_path, **{failing: "1"})

    assert not any("migrate_schemas" in call for call in calls)


def test_a_first_deploy_leaves_the_migrations_to_the_backend(tmp_path: Path) -> None:
    result, calls = _deploy(tmp_path, NO_POSTGRES="1")

    assert result.returncode == 0, result.stdout + result.stderr
    assert not any("migrate_schemas" in call for call in calls)
    _position(calls, r"docker compose up -d postgres ")


def test_the_env_warnings_name_variables_without_their_values(tmp_path: Path) -> None:
    result, _calls = _deploy(
        tmp_path,
        extra_env_lines="SMTP_PASSWORD=ab$cd-the-rest\n",
        secrets={"REDIS_PASSWORD": "short-redis-secret"},
    )

    assert "SMTP_PASSWORD" in result.stderr
    assert "the-rest" not in result.stdout + result.stderr
    assert "shorter than 32 characters" in result.stderr
    assert "REDIS_PASSWORD" in result.stderr
    assert "short-redis-secret" not in result.stdout + result.stderr
    assert "chmod 600 .env" in result.stderr


def test_a_short_secret_stops_the_deploy(tmp_path: Path) -> None:
    result, calls = _deploy(tmp_path, secrets={"REDIS_PASSWORD": "short-redis-secret"})

    assert result.returncode == 1
    assert "shorter than 32 characters" in result.stderr
    assert "REDIS_PASSWORD" in result.stderr
    assert "ALLOW_SHORT_SECRETS=1" in result.stderr
    assert "short-redis-secret" not in result.stdout + result.stderr
    assert not any("compose build" in call for call in calls)


def test_allow_short_secrets_deploys_with_a_warning(tmp_path: Path) -> None:
    result, calls = _deploy(
        tmp_path,
        secrets={"REDIS_PASSWORD": "short-redis-secret"},
        ALLOW_SHORT_SECRETS="1",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "shorter than 32 characters" in result.stderr
    assert "REDIS_PASSWORD" in result.stderr
    _position(calls, r"docker compose build")


def test_a_secret_that_is_not_set_is_not_short(tmp_path: Path) -> None:
    # The .env names no APP_DB_PASSWORD, which the check reads as well.
    result, _calls = _deploy(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "shorter than 32 characters" not in result.stderr


def test_a_placeholder_in_any_case_stops_the_deploy(tmp_path: Path) -> None:
    result, calls = _deploy(tmp_path, extra_env_lines="EMAIL_HOST_PASSWORD=Change_Me\n")

    assert result.returncode == 1
    assert "EMAIL_HOST_PASSWORD" in result.stderr
    assert "Change_Me" not in result.stderr
    assert not any("compose build" in call for call in calls)


def test_a_restored_database_waiting_for_its_erasure_replay_stops_the_deploy(
    tmp_path: Path,
) -> None:
    result, calls = _deploy(tmp_path, REPLAY_PENDING="1")

    assert result.returncode == 1
    assert "erasure replay" in result.stderr
    assert not any("compose build" in call for call in calls)
    assert not any("compose up" in call for call in calls)
