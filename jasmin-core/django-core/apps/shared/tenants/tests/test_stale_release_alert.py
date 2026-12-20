"""``alert_on_stale_release``: a mail to the admins, at most once a week, while
the running release is more than 14 days old. The release name deploy.sh gives
an image starts with its UTC build time."""

from __future__ import annotations

import datetime
import uuid

import pytest
import time_machine

from apps.shared.tenants.management.commands.run_periodic_tasks_now import (
    periodic_tasks,
)
from apps.shared.tenants.tasks import alert_on_stale_release, release_built_at

# A Monday, clear of any year boundary.
_NOW = datetime.datetime(2026, 6, 15, 12, 0, tzinfo=datetime.UTC)


@pytest.fixture(autouse=True)
def clock():
    with time_machine.travel(_NOW, tick=False) as traveller:
        yield traveller


@pytest.fixture(autouse=True)
def private_cache(settings):
    """The weekly throttle lives in the cache: one of the test's own."""
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": f"test-stale-release-{uuid.uuid4().hex}",
        }
    }


def _run(django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        return alert_on_stale_release.call_local()


class TestReleaseBuiltAt:
    def test_reads_the_build_time_of_a_deploy_release(self):
        assert release_built_at("20260601-093000-c099dd2c") == datetime.datetime(
            2026, 6, 1, 9, 30, tzinfo=datetime.UTC
        )

    @pytest.mark.parametrize("release", ["", "latest", "20261399-000000-abc"])
    def test_any_other_name_has_no_build_time(self, release):
        assert release_built_at(release) is None


@pytest.mark.django_db
class TestAlertOnStaleRelease:
    def test_a_fresh_release_sends_nothing(
        self, monkeypatch, mailoutbox, django_capture_on_commit_callbacks
    ):
        monkeypatch.setenv("JASMIN_RELEASE", "20260610-080000-c099dd2c")

        result = _run(django_capture_on_commit_callbacks)

        assert result == {"age_days": 5, "alerts": 0}
        assert mailoutbox == []

    def test_an_old_release_mails_the_admins(
        self, monkeypatch, mailoutbox, django_capture_on_commit_callbacks
    ):
        monkeypatch.setenv("JASMIN_RELEASE", "20260520-080000-c099dd2c")

        result = _run(django_capture_on_commit_callbacks)

        assert result == {"age_days": 26, "alerts": 1}
        assert len(mailoutbox) == 1
        assert "26 days" in mailoutbox[0].subject
        assert "20260520-080000-c099dd2c" in mailoutbox[0].body

    def test_mails_once_a_week(
        self, monkeypatch, mailoutbox, django_capture_on_commit_callbacks, clock
    ):
        monkeypatch.setenv("JASMIN_RELEASE", "20260520-080000-c099dd2c")

        _run(django_capture_on_commit_callbacks)
        clock.shift(datetime.timedelta(days=1))
        _run(django_capture_on_commit_callbacks)
        clock.shift(datetime.timedelta(days=7))
        _run(django_capture_on_commit_callbacks)

        assert len(mailoutbox) == 2

    def test_without_a_deploy_release_it_stays_quiet(
        self, monkeypatch, mailoutbox, django_capture_on_commit_callbacks
    ):
        monkeypatch.delenv("JASMIN_RELEASE", raising=False)

        result = _run(django_capture_on_commit_callbacks)

        assert result == {"age_days": -1, "alerts": 0}
        assert mailoutbox == []


class TestRegistration:
    def test_the_dev_runner_lists_it(self):
        assert (
            dict(periodic_tasks())["apps.shared.tenants.tasks.alert_on_stale_release"]
            is alert_on_stale_release
        )
