"""Tests for ``apps.gdpr.tasks.alert_on_mass_deletes``.

The task watches ``auditlog.LogEntry`` for DELETE actions on
``SENSITIVE_DELETION_MODELS`` (PII / legally-relevant tables) and
alerts when one actor exceeds the threshold within the rolling
window.

The per-actor alert window lives in the cache, so an autouse fixture clears it
between tests.

Tests insert ``LogEntry`` rows directly rather than driving real
deletes through the ORM. django-auditlog needs middleware to set
``actor`` from a request, which doesn't exist in a Huey-task unit
test context. Going through the model layer is the right shape for
end-to-end tests of the audit pipeline; here we just need rows
in the shape the alert will read.
"""

from __future__ import annotations

import datetime
import json
from collections import Counter
from unittest.mock import patch

import pytest
from auditlog.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.utils import timezone

from apps.commissioning.models import Member
from apps.commissioning.tests.factories import (
    JasminUserFactory,
)
from apps.gdpr import tasks as gdpr_tasks
from apps.payments.models import BillingProfile


@pytest.fixture(autouse=True)
def _fresh_alert_windows():
    cache.clear()
    yield
    cache.clear()


def _alerted(schema_name: str, actor_id: str) -> bool:
    return (
        cache.get(f"ops-alert:audit.mass_delete:{schema_name}:{actor_id}") is not None
    )


def _log_delete(
    *,
    actor,
    model,
    object_pk: str = "abc123",
    age: datetime.timedelta = datetime.timedelta(minutes=10),
) -> LogEntry:
    """Insert a LogEntry row that looks like a DELETE on ``model``.

    ``timestamp`` is ``auto_now_add``-ish in django-auditlog, so we
    set it via .update() after the insert to get a deterministic
    time inside the test's MASS_DELETE_WINDOW.
    """
    entry = LogEntry.objects.create(
        content_type=ContentType.objects.get_for_model(model),
        object_pk=object_pk,
        object_id=None,
        object_repr=f"{model.__name__}#{object_pk}",
        action=LogEntry.Action.DELETE,
        changes=json.dumps({}),
        actor=actor,
    )
    LogEntry.objects.filter(pk=entry.pk).update(timestamp=timezone.now() - age)
    return entry


@pytest.mark.django_db
class TestMassDeleteAlerts:
    def test_no_alert_below_threshold(self, tenant):
        actor = JasminUserFactory()
        # One fewer than threshold — no burst.
        for i in range(gdpr_tasks.mass_delete_threshold() - 1):
            _log_delete(actor=actor, model=Member, object_pk=f"m{i}")

        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks.alert_on_mass_deletes.call_local()

        mock_mail.assert_not_called()
        assert not _alerted(tenant.schema_name, str(actor.pk))

    def test_a_failed_mail_leaves_the_burst_to_the_next_run(
        self, tenant, django_capture_on_commit_callbacks
    ):
        actor = JasminUserFactory()
        for i in range(gdpr_tasks.mass_delete_threshold()):
            _log_delete(actor=actor, model=Member, object_pk=f"m{i}")

        with (
            patch(
                "apps.shared.ops_alerts.mail_admins",
                side_effect=ConnectionError("smtp down"),
            ) as mail,
            django_capture_on_commit_callbacks(execute=True),
        ):
            gdpr_tasks.alert_on_mass_deletes.call_local()

        mail.assert_called_once()
        assert not _alerted(tenant.schema_name, str(actor.pk))

    def test_a_changed_setting_moves_the_threshold(self, tenant, settings):
        settings.MASS_DELETE_THRESHOLD = 2
        actor = JasminUserFactory()
        for i in range(2):
            _log_delete(actor=actor, model=Member, object_pk=f"m{i}")

        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks.alert_on_mass_deletes.call_local()

        mock_mail.assert_called_once()
        assert "Threshold: 2" in mock_mail.call_args.kwargs["message"]

    def test_alerts_at_threshold(self, tenant):
        actor = JasminUserFactory()
        for i in range(gdpr_tasks.mass_delete_threshold()):
            _log_delete(actor=actor, model=Member, object_pk=f"m{i}")

        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks.alert_on_mass_deletes.call_local()

        mock_mail.assert_called_once()
        kwargs = mock_mail.call_args.kwargs
        assert "mass-delete burst" in kwargs["subject"]
        assert str(actor.pk) in kwargs["message"]
        assert "commissioning.Member" in kwargs["message"]
        assert str(gdpr_tasks.mass_delete_threshold()) in kwargs["message"]
        # Triage starts from a query on the tenant's audit log (no Django
        # admin is installed).
        assert (
            f'FROM "{tenant.schema_name}".auditlog_logentry '
            f"WHERE actor_id = '{actor.pk}' AND action = {LogEntry.Action.DELETE}"
        ) in kwargs["message"]
        assert "/admin/" not in kwargs["message"]
        # The window is claimed, so the next run inside it is suppressed.
        assert _alerted(tenant.schema_name, str(actor.pk))

    def test_alerts_aggregate_across_sensitive_models(self, tenant):
        """Two sensitive models, neither alone over threshold, but the
        SUM by the same actor crosses it."""
        actor = JasminUserFactory()
        half = gdpr_tasks.mass_delete_threshold() // 2 + 1
        for i in range(half):
            _log_delete(actor=actor, model=Member, object_pk=f"m{i}")
            _log_delete(actor=actor, model=BillingProfile, object_pk=f"b{i}")

        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks.alert_on_mass_deletes.call_local()

        mock_mail.assert_called_once()
        body = mock_mail.call_args.kwargs["message"]
        assert "commissioning.Member" in body
        assert "payments.BillingProfile" in body


@pytest.mark.django_db
class TestTriageQuery:
    def test_quotes_the_schema_and_the_actor_and_runs_as_the_app_role(self):
        # Both come from rows the app writes, and the operator pastes the query
        # into psql.
        bursts = [(('farm"x', "o'id"), Counter({"commissioning.Member": 30}), 30)]

        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks._send_mass_delete_ops_alert(bursts, threshold=5)

        body = mock_mail.call_args.kwargs["message"]
        assert 'FROM "farm""x".auditlog_logentry ' in body
        assert "WHERE actor_id = 'o''id' " in body
        assert 'psql -U "${APP_DB_USER:-$POSTGRES_USER}"' in body


class TestNonSensitiveIgnored:
    def test_non_sensitive_model_deletes_dont_trigger(self, tenant):
        """``LogEntry`` for a model NOT in ``SENSITIVE_DELETION_MODELS``
        must not contribute to any actor's burst count."""
        actor = JasminUserFactory()
        # ContentType is itself a non-sensitive table — use it as the
        # stand-in for "some operational model we don't care about".
        ct = ContentType.objects.get_for_model(ContentType)
        # Confirm precondition: this label is genuinely outside the set.
        assert f"{ct.app_label}.{ct.model}" not in {
            m.lower() for m in gdpr_tasks.SENSITIVE_DELETION_MODELS
        }
        for i in range(gdpr_tasks.mass_delete_threshold() * 3):
            LogEntry.objects.create(
                content_type=ct,
                object_pk=f"ct{i}",
                object_repr=f"ContentType#{i}",
                action=LogEntry.Action.DELETE,
                changes=json.dumps({}),
                actor=actor,
            )

        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks.alert_on_mass_deletes.call_local()

        mock_mail.assert_not_called()


@pytest.mark.django_db
class TestAnonymousActor:
    def test_actor_null_rows_are_ignored(self, tenant):
        """System / migration deletes (``actor_id IS NULL``) must not
        trigger alerts — the retention sweep alone would produce
        constant false positives if they did."""
        for i in range(gdpr_tasks.mass_delete_threshold() * 2):
            _log_delete(actor=None, model=Member, object_pk=f"m{i}")

        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks.alert_on_mass_deletes.call_local()

        mock_mail.assert_not_called()


@pytest.mark.django_db
class TestWindowAndCooldown:
    def test_deletes_outside_window_are_ignored(self, tenant):
        actor = JasminUserFactory()
        for i in range(gdpr_tasks.mass_delete_threshold()):
            _log_delete(
                actor=actor,
                model=Member,
                object_pk=f"old{i}",
                age=gdpr_tasks.MASS_DELETE_WINDOW + datetime.timedelta(minutes=10),
            )

        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks.alert_on_mass_deletes.call_local()

        mock_mail.assert_not_called()

    def test_cooldown_suppresses_second_alert(self, tenant):
        actor = JasminUserFactory()
        for i in range(gdpr_tasks.mass_delete_threshold()):
            _log_delete(actor=actor, model=Member, object_pk=f"m{i}")

        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks.alert_on_mass_deletes.call_local()
        mock_mail.assert_called_once()

        # Second run within cooldown — same burst, no fresh alert.
        with patch.object(gdpr_tasks, "alert_operator") as mock_mail:
            gdpr_tasks.alert_on_mass_deletes.call_local()
        mock_mail.assert_not_called()
