"""``docker_entrypoint.sh`` starts neither gunicorn nor huey on a restored
database whose erasures have not been replayed.

``backups/restore.sh`` marks the database it swaps in with a comment. It holds
the personal data of everyone erased since the backup, so nothing may serve it
and no task may mail those people until a real run of ``manage.py
replay_gdpr_deletions`` has removed the mark. That run goes through the same
entrypoint, as ``manage``. The script runs here with ``psql``, ``python`` and
``gunicorn`` stubbed on the PATH; the psql stub answers with the database's
comment.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[3] / "docker_entrypoint.sh"
MARK = "jasmin:erasure-replay-pending"

# Prints what the file ``comment`` holds for the entrypoint's question about
# the database's comment, or fails while ``psql_fails`` exists; any other call
# succeeds, as the wait for Postgres expects.
_PSQL = """#!/bin/sh
case "$*" in
    *shobj_description*)
        [ ! -f "$STUB/psql_fails" ] || exit 2
        cat "$STUB/comment" 2>/dev/null || true
        ;;
esac
exit 0
"""
# python and gunicorn record what they were started with.
_RECORDS = '#!/bin/sh\necho "$(basename "$0") $*" >> "$STUB/started"\n'


@dataclass
class Container:
    stub: Path
    bin: Path

    def comment_on_database(self, text: str) -> None:
        (self.stub / "comment").write_text(f"{text}\n")

    def fail_the_comment_read(self) -> None:
        (self.stub / "psql_fails").touch()

    def started(self) -> str:
        record = self.stub / "started"
        return record.read_text() if record.exists() else ""

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        inherited = {
            key: value
            for key, value in os.environ.items()
            if key not in {"REDIS_URL", "SEED_DEV_TENANT", "SKIP_COLLECTSTATIC"}
        }
        return subprocess.run(
            ["bash", str(ENTRYPOINT), *args],
            cwd=self.stub,
            env={
                **inherited,
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "STUB": str(self.stub),
                "POSTGRES_HOST": "postgres",
                "POSTGRES_DB": "jasmin",
                "POSTGRES_USER": "jasmin_app",
                "POSTGRES_PASSWORD": "secret",
                "SKIP_MIGRATIONS": "1",
                "DEBUG": "True",
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )


@pytest.fixture
def container(tmp_path: Path) -> Container:
    if not ENTRYPOINT.is_file():
        pytest.skip("docker_entrypoint.sh is not in this checkout")
    container = Container(stub=tmp_path / "stub", bin=tmp_path / "bin")
    container.stub.mkdir()
    container.bin.mkdir()
    for name, body in (("psql", _PSQL), ("python", _RECORDS), ("gunicorn", _RECORDS)):
        stub = container.bin / name
        stub.write_text(body)
        stub.chmod(0o755)
    return container


class TestARestoredDatabaseStaysClosed:
    @pytest.mark.parametrize("args", [("gunicorn",), ("huey",), ()])
    def test_the_app_does_not_start_while_the_mark_is_set(self, container, args):
        container.comment_on_database(MARK)

        result = container.run(*args)

        assert result.returncode == 1
        assert "replay_gdpr_deletions" in result.stderr
        # Not the migrations either, nor the super-admin bootstrap.
        assert container.started() == ""

    def test_the_replay_itself_goes_through(self, container):
        container.comment_on_database(MARK)

        result = container.run("manage", "replay_gdpr_deletions", "--ledger", "-")

        assert result.returncode == 0, result.stderr
        assert "python manage.py replay_gdpr_deletions --ledger -" in (
            container.started()
        )

    @pytest.mark.parametrize("comment", [None, "the farm's database"])
    def test_a_database_without_the_mark_starts(self, container, comment):
        if comment is not None:
            container.comment_on_database(comment)

        result = container.run("gunicorn")

        assert result.returncode == 0, result.stderr
        assert "gunicorn config.wsgi:application" in container.started()

    def test_a_comment_it_cannot_read_does_not_start(self, container):
        container.fail_the_comment_read()

        result = container.run("gunicorn")

        assert result.returncode == 1
        assert "NOT STARTING" in result.stderr
        assert container.started() == ""
