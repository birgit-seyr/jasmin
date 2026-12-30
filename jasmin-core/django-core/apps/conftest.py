"""Suite-wide pytest fixtures, loaded for every test under ``apps/``.

The app fixtures live in each app's ``tests/conftest.py``, most of them
re-exported from the commissioning one. Only what has to hold for every test,
whichever conftest it sits under, goes here.
"""

from __future__ import annotations

import contextlib
import datetime
import os
from typing import cast

import pytest
import time_machine
from django.core.files.storage import default_storage
from django.db import connection
from django.dispatch import receiver
from django.test import override_settings
from django.test.signals import setting_changed
from hypothesis import HealthCheck, settings

from core.protected_media import SignedTenantFileSystemStorage

pytest_plugins = ["pytester"]

# The property tests' profile under `make mutation-backend`. mutmut calls each
# test several times in one process, which Hypothesis takes for one test run
# from differing executors; and fixed examples let a rerun kill the same mutants.
settings.register_profile(
    "mutation",
    derandomize=True,
    suppress_health_check=[HealthCheck.differing_executors],
)


def _skip_reason(report: pytest.TestReport | pytest.CollectReport) -> str:
    longrepr = report.longrepr
    if isinstance(longrepr, tuple):
        return longrepr[2].removeprefix("Skipped: ")
    return str(longrepr)


def _skips_failing_ci(config: pytest.Config) -> list[tuple[str, str]]:
    """The ``(test id, reason)`` of every skipped test, in a CI run.

    The guard tests skip themselves when a file or binary they check is missing
    (react-core, restore.sh, Ghostscript, WeasyPrint's libraries). In CI all of
    them are present, so a skip there means a path moved or an install broke,
    and the run fails.
    """
    if not os.environ.get("CI"):
        return []
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if reporter is None:
        return []
    return [
        (report.nodeid, _skip_reason(report))
        for report in reporter.stats.get("skipped", [])
    ]


def pytest_sessionfinish(session: pytest.Session) -> None:
    if session.exitstatus == pytest.ExitCode.OK and _skips_failing_ci(session.config):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, config: pytest.Config) -> None:
    unexpected = _skips_failing_ci(config)
    if not unexpected:
        return
    terminalreporter.section("skipped in CI", sep="=", red=True, bold=True)
    for nodeid, reason in unexpected:
        terminalreporter.line(f"{nodeid}: {reason}")
    terminalreporter.line("A CI run skips no test (apps/conftest.py).")


@receiver(setting_changed)
def _storage_follows_media_root(*, setting, **kwargs) -> None:
    """django-tenants' storage keeps the folder it read first, so a test that
    points ``MEDIA_ROOT`` at its own folder would write into another."""
    if setting == "MEDIA_ROOT":
        storage = cast(SignedTenantFileSystemStorage, default_storage)
        with contextlib.suppress(AttributeError):
            del storage.relative_media_root


@pytest.fixture(autouse=True, scope="session")
def _media_in_a_temporary_folder(tmp_path_factory):
    """Keep the files the suite stores out of the checkout's media folder."""
    with override_settings(MEDIA_ROOT=tmp_path_factory.mktemp("media")):
        yield


@pytest.fixture(autouse=True)
def _suite_clock():
    """Start every test at noon on Monday of ISO week 15 of 2026.

    The factories and most tests carry fixed 2026 dates, and the code they
    exercise compares them with today. On the real clock such a test goes red
    once its dates lie in the past. The clock ticks on, so two rows written
    in one test keep distinct timestamps. A test that needs another day
    travels there itself, and its travel nests inside this one.
    """
    with time_machine.travel(datetime.datetime(2026, 4, 6, 12, 0), tick=True):
        yield


@pytest.fixture(autouse=True)
def _end_on_public_schema():
    """Switch the connection back to the public schema after every test.

    ``TenantMainMiddleware`` switches it to the schema a request resolves and
    never switches back, so a routed request made without the ``tenant``
    fixture (``anon_client``, a bare ``APIClient()``) would leave the next test
    on ``test_pytest``. That test would then find tenant data it never asked
    for, and a session fixture it sets up could not create its Tenant, which
    django-tenants allows only on the public schema. ``set_schema_to_public``
    runs no query, so this holds for tests without database access too.
    """
    yield
    connection.set_schema_to_public()


@pytest.fixture(autouse=True)
def _no_jasmin_host_from_the_environment(monkeypatch):
    """Run every test as standalone jasmin, whatever the shell exports.

    Without a ``JASMIN_HOST`` setting, ``apps.shared.host_capabilities`` reads
    the environment variable, which a dev stack sets to preview Tapir mode. A
    suite started from such a shell would otherwise run in Tapir mode, and every
    commissioning test would plan from imported demand. Tests that need a host
    name set it themselves.
    """
    monkeypatch.delenv("JASMIN_HOST", raising=False)
