"""The operator's daily alert on emails that did not go out
(``apps.notifications.tasks.alert_on_unsent_emails``)."""

from __future__ import annotations

import datetime
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.notifications import tasks as notification_tasks
from apps.notifications.models import EmailLog
from apps.shared.tenants.models import Tenant

ADDRESS = "maria@example.org"


@pytest.fixture(autouse=True)
def _empty_log(tenant):
    EmailLog.objects.all().delete()


def _row(status: str, error: str = "", *, age_hours: int = 1) -> None:
    row = EmailLog.objects.create(
        recipient=ADDRESS, subject="Invoice for Maria", status=status, error=error
    )
    # ``created_at`` is ``auto_now_add``.
    EmailLog.objects.filter(pk=row.pk).update(
        created_at=timezone.now() - datetime.timedelta(hours=age_hours)
    )


def _run():
    with patch.object(notification_tasks, "alert_operator") as alert:
        notification_tasks.alert_on_unsent_emails.call_local()
    return alert


@pytest.mark.django_db
class TestUnsentEmailsAlert:
    def test_one_alert_counts_what_failed_and_what_was_held_back(self, tenant):
        _row("failed", "SMTPAuthenticationError: (535, b'refused')")
        _row("failed", "SMTPAuthenticationError: (535, b'refused')")
        _row("failed", "gaierror: [Errno 8] host not found")
        _row("rate_limited", "max_emails_per_hour=50")
        _row("sent")

        alert = _run()

        alert.assert_called_once()
        subject, body = alert.call_args.args
        assert subject == "emails not sent at 1 tenant(s)"
        assert (
            f"{tenant.schema_name}: 3 failed (SMTPAuthenticationError 2, gaierror 1), "
            "1 rate-limited, 1 sent"
        ) in body

    def test_held_back_emails_alone_are_reported(self, tenant):
        _row("rate_limited", "max_emails_per_hour=50")

        _subject, body = _run().call_args.args

        assert f"{tenant.schema_name}: 0 failed, 1 rate-limited, 0 sent" in body

    @pytest.mark.parametrize(
        "error",
        [
            f"{{'{ADDRESS}': (550, b'no such user')}}",
            f"{ADDRESS}: no such user",
            f"SMTPRecipientsRefused: {{'{ADDRESS}': (550, b'no such user')}}",
        ],
    )
    def test_no_address_and_no_error_text_reaches_the_alert(self, tenant, error):
        _row("failed", error)

        subject, body = _run().call_args.args

        for private in (ADDRESS, "no such user", "Invoice for Maria"):
            assert private not in subject + body

    def test_an_error_without_a_class_counts_as_unknown(self, tenant):
        _row("failed", f"{{'{ADDRESS}': (550, b'no such user')}}")

        _subject, body = _run().call_args.args

        assert "1 failed (unknown 1)" in body

    def test_rows_older_than_a_day_raise_no_alert(self, tenant):
        _row("failed", "OSError: unreachable", age_hours=25)
        _row("rate_limited", "max_emails_per_hour=50", age_hours=25)

        _run().assert_not_called()

    def test_other_statuses_raise_no_alert(self, tenant):
        for status in ("sent", "pending", "suppressed"):
            _row(status)

        _run().assert_not_called()

    def test_a_deactivated_tenant_is_left_out(self, tenant):
        _row("failed", "OSError: unreachable")
        Tenant.objects.filter(pk=tenant.pk).update(is_active=False)

        _run().assert_not_called()
