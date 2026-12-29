"""Tests for ``apps.accounts.tasks.alert_on_axes_bursts`` and
``prune_old_sign_in_failures``.

The alert windows (per IP, per login, for the platform) live in the cache, which
the accounts conftest clears around every test.
"""

from __future__ import annotations

import datetime
from unittest.mock import patch

import pytest
from axes.models import AccessAttempt, AccessLog
from django.core.cache import cache
from django.utils import timezone

from apps.accounts import tasks as axes_tasks
from apps.shared.retention import SIGN_IN_FAILURE_RETENTION_DAYS

ONE_HOUR = datetime.timedelta(hours=1)


def _alerted(ip: str) -> bool:
    return cache.get(f"ops-alert:axes.burst:{ip}") is not None


def _account_alerted(tenant, username: str) -> bool:
    key = axes_tasks._account_burst_key(tenant.schema_name, username)
    return cache.get(f"ops-alert:{key}") is not None


def _platform_alerted() -> bool:
    return cache.get(f"ops-alert:{axes_tasks.PLATFORM_BURST_KEY}") is not None


def _attempt(
    ip: str,
    *,
    username: str | None = "test",
    user_agent: str = "ua",
    failures: int = 1,
    age: datetime.timedelta = datetime.timedelta(minutes=10),
):
    """Record an AccessAttempt with ``failures_since_start=failures``.

    django-axes upserts on the unique ``(username, ip, user_agent)``
    triple, so a real brute-force burst is ONE row whose
    ``failures_since_start`` counter ticks up — not N rows. We mirror
    that with ``update_or_create``.

    ``attempt_time`` is ``auto_now``, so we have to update() after the
    insert to set a deterministic time inside the test's BURST_WINDOW.
    """
    obj, _ = AccessAttempt.objects.update_or_create(
        ip_address=ip,
        user_agent=user_agent,
        username=username,
        defaults={
            "get_data": "",
            "post_data": "",
            "http_accept": "",
            "path_info": "/",
            "failures_since_start": failures,
        },
    )
    AccessAttempt.objects.filter(pk=obj.pk).update(attempt_time=timezone.now() - age)
    return obj


@pytest.mark.django_db
class TestAlertOnAxesBursts:
    def test_no_alert_below_threshold(self, tenant):
        _attempt("1.2.3.4", failures=axes_tasks.burst_threshold() - 1)

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_not_called()
        assert not _alerted("1.2.3.4")

    def test_a_changed_failure_limit_moves_the_threshold(self, tenant, settings):
        settings.AXES_FAILURE_LIMIT = 2
        _attempt("1.2.3.4", failures=2)

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_called_once()

    def test_alerts_at_threshold(self, tenant):
        _attempt("1.2.3.4", failures=axes_tasks.burst_threshold())

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_called_once()
        # Subject reports a count of 1 (one IP), body lists the IP+count.
        subject, body = mock_mail.call_args.args[0], mock_mail.call_args.args[1]
        assert "1 brute-force burst" in subject
        assert "1.2.3.4" in body
        assert str(axes_tasks.burst_threshold()) in body
        assert _alerted("1.2.3.4")

    def test_attempts_outside_window_are_ignored(self, tenant):
        # In-window failures stay below threshold; old failures are on a
        # different (username, ip, ua) row so they don't merge.
        _attempt(
            "1.2.3.4",
            username="fresh",
            failures=axes_tasks.burst_threshold() - 1,
        )
        _attempt(
            "1.2.3.4",
            username="old",
            failures=5,
            age=axes_tasks.BURST_WINDOW + datetime.timedelta(minutes=5),
        )

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_not_called()

    def test_cooldown_suppresses_second_alert(self, tenant):
        _attempt("1.2.3.4", failures=axes_tasks.burst_threshold())

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()
            axes_tasks.alert_on_axes_bursts.call_local()

        # Second run sees the same burst but skips due to the per-IP
        # cooldown — only one email goes out.
        assert mock_mail.call_count == 1

    def test_a_failed_mail_leaves_the_burst_to_the_next_run(
        self, tenant, django_capture_on_commit_callbacks
    ):
        _attempt("1.2.3.4", failures=axes_tasks.burst_threshold())

        with (
            patch(
                "apps.shared.ops_alerts.mail_admins",
                side_effect=ConnectionError("smtp down"),
            ) as mail,
            django_capture_on_commit_callbacks(execute=True),
        ):
            axes_tasks.alert_on_axes_bursts.call_local()

        mail.assert_called_once()
        assert not _alerted("1.2.3.4")

    def test_separate_ips_each_alert_independently(self, tenant):
        _attempt("1.2.3.4", failures=axes_tasks.burst_threshold())
        _attempt("5.6.7.8", failures=axes_tasks.burst_threshold())

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        # One email per task run, listing both bursts inside it.
        mock_mail.assert_called_once()
        body = mock_mail.call_args.args[1]
        assert "1.2.3.4" in body
        assert "5.6.7.8" in body

    def test_one_login_guessed_from_several_addresses_alerts(self, tenant):
        # 12 failures on one login, no address with more than 3.
        for i in range(4):
            _attempt(f"10.0.0.{i}", username="office@example.com", failures=3)

        with (
            patch.object(axes_tasks, "alert_operator") as mock_mail,
            patch.object(axes_tasks, "log") as security_log,
        ):
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_called_once()
        subject, body = mock_mail.call_args.args[0], mock_mail.call_args.args[1]
        assert "1 brute-force burst" in subject
        assert tenant.schema_name in body
        assert "failed=12" in body
        assert "addresses=4" in body
        # The mail names the tenant; only the security log names the login.
        assert "office@example.com" not in body
        security_log.warning.assert_called_once()
        message, *args = security_log.warning.call_args.args
        assert message.startswith("axes.account_burst ")
        assert "office@example.com" in args
        assert _account_alerted(tenant, "office@example.com")

    def test_many_failures_on_one_login_from_one_address_are_that_address_burst_only(
        self, tenant
    ):
        _attempt("1.2.3.4", username="office@example.com", failures=12)

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_called_once()
        subject, body = mock_mail.call_args.args[0], mock_mail.call_args.args[1]
        assert "1 brute-force burst" in subject
        assert "1.2.3.4" in body
        assert not _account_alerted(tenant, "office@example.com")

    def test_a_login_below_its_threshold_raises_no_alert(self, tenant):
        for i in range(3):
            _attempt(f"10.0.0.{i}", username="office@example.com", failures=3)

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_not_called()
        assert not _account_alerted(tenant, "office@example.com")

    def test_failures_without_a_login_count_for_the_address_only(self, tenant):
        _attempt("1.2.3.4", username=None, failures=axes_tasks.burst_threshold())

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_called_once()
        subject, body = mock_mail.call_args.args[0], mock_mail.call_args.args[1]
        assert "1 brute-force burst" in subject
        assert "1.2.3.4" in body
        assert "On one login" not in body

    def test_guessing_spread_over_logins_and_addresses_alerts_for_the_platform(
        self, tenant
    ):
        # 52 failures; no address reaches 5 and no login 10.
        for i in range(13):
            _attempt(f"10.0.1.{i}", username=f"user{i}@example.com", failures=4)

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_called_once()
        subject, body = mock_mail.call_args.args[0], mock_mail.call_args.args[1]
        assert "1 brute-force burst" in subject
        assert "52" in body
        assert _platform_alerted()

    def test_a_bursting_address_is_not_counted_into_the_platform_spread(self, tenant):
        _attempt("1.2.3.4", failures=60)

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()

        mock_mail.assert_called_once()
        assert "1 brute-force burst" in mock_mail.call_args.args[0]
        assert not _platform_alerted()

    def test_the_second_run_repeats_no_login_alert(self, tenant):
        for i in range(4):
            _attempt(f"10.0.0.{i}", username="office@example.com", failures=3)

        with patch.object(axes_tasks, "alert_operator") as mock_mail:
            axes_tasks.alert_on_axes_bursts.call_local()
            axes_tasks.alert_on_axes_bursts.call_local()

        assert mock_mail.call_count == 1


@pytest.mark.django_db
class TestPruneOldSignInFailures:
    def test_rows_past_the_window_go_and_newer_ones_stay(self, tenant):
        window = datetime.timedelta(days=SIGN_IN_FAILURE_RETENTION_DAYS)
        old = _attempt("1.2.3.4", username="old", age=window + ONE_HOUR)
        recent = _attempt("1.2.3.4", username="recent", age=window - ONE_HOUR)

        axes_tasks.prune_old_sign_in_failures.call_local()

        assert not AccessAttempt.objects.filter(pk=old.pk).exists()
        assert AccessAttempt.objects.filter(pk=recent.pk).exists()

    def test_a_stray_success_row_goes_too(self, tenant):
        row = AccessLog.objects.create(
            username="old", ip_address="1.2.3.4", user_agent="ua", path_info="/"
        )
        AccessLog.objects.filter(pk=row.pk).update(
            attempt_time=timezone.now()
            - datetime.timedelta(days=SIGN_IN_FAILURE_RETENTION_DAYS + 1)
        )

        axes_tasks.prune_old_sign_in_failures.call_local()

        assert not AccessLog.objects.filter(pk=row.pk).exists()
