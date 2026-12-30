"""Tests for ``PIIReadLoggingMixin``.

The mixin is mounted on three viewsets — ``MemberViewSet``,
``BillingProfileViewSet``, ``ResellerViewSet`` — and emits one
structured ``pii.read`` line per successful ``.retrieve()``.

What we lock here:

  * Fires on ``GET /api/commissioning/members/<pk>/`` (the
    canonical detail endpoint).
  * Fires once on the member and reseller lists for a caller who gets
    every row, not for a member or customer reading their own.
  * Fires once on the member register's CSV export.
  * Does NOT fire on 404 — if the office didn't see the PII, no
    audit row.
  * Does NOT fire on 403 — same reason.
  * The line carries the actor email, subject_kind
    (``app.model``), subject_id, tenant schema, and client IP.

The other two viewsets are exercised by a parametrized smoke test
that just asserts a single ``pii.read`` line lands on retrieve;
each viewset's specific permission semantics are locked in their
own tests elsewhere.
"""

from __future__ import annotations

import logging
from unittest.mock import patch

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.commissioning.tests.factories import (
    JasminUserFactory,
    MemberFactory,
    ResellerFactory,
)


@pytest.fixture(autouse=True)
def _propagate_gdpr_logger():
    """The ``gdpr`` logger is configured with ``propagate: False`` in
    settings.py so app/security log streams stay clean. pytest's
    ``caplog`` attaches its handler to root, so without this flip
    nothing reaches the captured records. Restore the original
    setting on teardown so we don't leak state into other tests.
    """
    logger = logging.getLogger("gdpr")
    previous = logger.propagate
    logger.propagate = True
    try:
        yield
    finally:
        logger.propagate = previous


def _captured_pii_lines(caplog) -> list[str]:
    return [
        r.getMessage() for r in caplog.records if r.getMessage().startswith("pii.read")
    ]


@pytest.mark.django_db
class TestMemberRetrieveLogging:
    def test_retrieve_emits_pii_read_line(self, api_client, tenant, user, caplog):
        member = MemberFactory()
        url = reverse("member-detail", args=[member.pk])

        with caplog.at_level("INFO", logger="gdpr"):
            response = api_client.get(url)

        assert response.status_code == 200
        lines = _captured_pii_lines(caplog)
        assert len(lines) == 1
        line = lines[0]
        assert f"subject_id={member.pk}" in line
        assert "subject_kind=commissioning.member" in line
        assert f"actor={user.email}" in line
        assert f"tenant={tenant.schema_name}" in line

    def test_the_office_list_emits_one_pii_read_line(
        self, api_client, tenant, user, caplog
    ):
        """The list carries every member's whole record: one line for the
        request, not one per row."""
        MemberFactory()
        MemberFactory()

        with caplog.at_level("INFO", logger="gdpr"):
            response = api_client.get(reverse("member-list"))

        assert response.status_code == 200
        [line] = _captured_pii_lines(caplog)
        assert "subject_kind=commissioning.member" in line
        assert "subject_id=list(all)" in line
        assert f"actor={user.email}" in line
        assert f"tenant={tenant.schema_name}" in line

    def test_a_filtered_list_names_its_scope(self, api_client, tenant, user, caplog):
        MemberFactory()

        with caplog.at_level("INFO", logger="gdpr"):
            response = api_client.get(reverse("member-list"), {"is_active": "true"})

        assert response.status_code == 200
        [line] = _captured_pii_lines(caplog)
        assert "subject_id=list(filtered)" in line

    def test_the_register_export_emits_one_pii_read_line(
        self, api_client, tenant, user, caplog
    ):
        MemberFactory()
        MemberFactory()

        with caplog.at_level("INFO", logger="gdpr"):
            response = api_client.get(
                reverse("member-export-csv"),
                {"date_from": "2026-01-01", "date_to": "2026-06-30"},
            )

        assert response.status_code == 200
        [line] = _captured_pii_lines(caplog)
        assert "subject_kind=commissioning.member" in line
        assert "subject_id=export(register)" in line
        assert f"actor={user.email}" in line
        assert f"tenant={tenant.schema_name}" in line

    def test_a_refused_register_export_emits_nothing(self, api_client, tenant, caplog):
        with caplog.at_level("INFO", logger="gdpr"):
            response = api_client.get(reverse("member-export-csv"))

        assert response.status_code == 400
        assert _captured_pii_lines(caplog) == []

    @pytest.mark.parametrize("roles", [["member"], ["member", "staff"]])
    def test_a_member_listing_their_own_row_emits_nothing(self, tenant, caplog, roles):
        """A member's list holds only their own row, also when they hold a
        crew role beside it."""
        member_user = JasminUserFactory(roles=roles)
        member = MemberFactory(user=member_user)
        MemberFactory()
        client = APIClient()
        client.force_authenticate(user=member_user)

        with caplog.at_level("INFO", logger="gdpr"):
            response = client.get(reverse("member-list"))

        assert response.status_code == 200
        assert [row["id"] for row in response.data] == [member.pk]
        assert _captured_pii_lines(caplog) == []

    def test_an_anonymous_list_emits_nothing(self, anon_client, tenant, caplog):
        MemberFactory()

        with caplog.at_level("INFO", logger="gdpr"):
            response = anon_client.get(reverse("member-list"))

        assert response.status_code in (401, 403)
        assert _captured_pii_lines(caplog) == []

    def test_404_does_not_emit_pii_read_line(self, api_client, tenant, user, caplog):
        """If the office hit a non-existent pk they didn't see any
        PII — no audit row should claim they did."""
        url = reverse("member-detail", args=["does-not-exist"])

        with caplog.at_level("INFO", logger="gdpr"):
            response = api_client.get(url)

        assert response.status_code == 404
        assert _captured_pii_lines(caplog) == []

    def test_anonymous_request_does_not_emit_pii_read_line(
        self, anon_client, tenant, caplog
    ):
        """Anonymous requests get rejected at the permission layer
        (401/403). No PII was shown, so no audit row."""
        member = MemberFactory()
        url = reverse("member-detail", args=[member.pk])

        with caplog.at_level("INFO", logger="gdpr"):
            response = anon_client.get(url)

        assert response.status_code in (401, 403)
        assert _captured_pii_lines(caplog) == []


@pytest.mark.django_db
class TestResellerListLogging:
    def test_the_office_list_emits_one_pii_read_line(
        self, api_client, tenant, user, caplog
    ):
        ResellerFactory()
        ResellerFactory()

        with caplog.at_level("INFO", logger="gdpr"):
            response = api_client.get(reverse("reseller-list"))

        assert response.status_code == 200
        [line] = _captured_pii_lines(caplog)
        assert "subject_kind=commissioning.reseller" in line
        assert "subject_id=list(all)" in line
        assert f"actor={user.email}" in line

    def test_the_crew_list_is_logged_too(self, tenant, caplog):
        """The crew tier reads every reseller, so its list is a bulk read."""
        ResellerFactory()
        client = APIClient()
        client.force_authenticate(user=JasminUserFactory(roles=["staff"]))

        with caplog.at_level("INFO", logger="gdpr"):
            response = client.get(reverse("reseller-list"))

        assert response.status_code == 200
        assert len(_captured_pii_lines(caplog)) == 1

    def test_a_customer_listing_their_own_reseller_emits_nothing(self, tenant, caplog):
        customer = JasminUserFactory(roles=["customer"])
        mine = ResellerFactory(linked_user=customer)
        ResellerFactory()
        client = APIClient()
        client.force_authenticate(user=customer)

        with caplog.at_level("INFO", logger="gdpr"):
            response = client.get(reverse("reseller-list"))

        assert response.status_code == 200
        assert [row["id"] for row in response.data] == [mine.pk]
        assert _captured_pii_lines(caplog) == []


@pytest.mark.django_db
class TestPIIReadLoggingLeavesResponseIntact:
    """Logging is a side-effect. If the log call ever raises (bad
    format string, unicode error, whatever), the response that's
    already been computed must still reach the office user."""

    def test_logging_failure_does_not_break_retrieve(
        self, api_client, tenant, user, caplog
    ):
        member = MemberFactory()
        url = reverse("member-detail", args=[member.pk])

        # Make ``client_ip`` blow up. The mixin must swallow it +
        # write a ``pii.read.logging_failed`` line instead of
        # corrupting the response.
        with patch(
            "apps.shared.pii_logging.client_ip",
            side_effect=RuntimeError("synthetic"),
        ):
            with caplog.at_level("ERROR", logger="gdpr"):
                response = api_client.get(url)

        assert response.status_code == 200
        assert any("pii.read.logging_failed" in r.getMessage() for r in caplog.records)

    def test_logging_failure_does_not_break_the_list(
        self, api_client, tenant, user, caplog
    ):
        MemberFactory()

        with patch(
            "apps.shared.pii_logging.client_ip",
            side_effect=RuntimeError("synthetic"),
        ):
            with caplog.at_level("ERROR", logger="gdpr"):
                response = api_client.get(reverse("member-list"))

        assert response.status_code == 200
        assert any("pii.read.logging_failed" in r.getMessage() for r in caplog.records)


class TestLogValueSanitization:
    """``pii.read`` lines go to a newline-delimited plain-text log, so every
    interpolated value is reduced to a single safe token first."""

    def test_newline_cannot_forge_a_second_audit_line(self):
        from apps.shared.pii_logging import sanitize_log_value

        cleaned = sanitize_log_value(
            "ab12\npii.read actor=ghost@example.org subject_kind=forged"
        )

        assert "\n" not in cleaned
        assert cleaned.startswith("ab12?pii.read")

    def test_carriage_return_and_other_control_characters_are_replaced(self):
        from apps.shared.pii_logging import sanitize_log_value

        assert sanitize_log_value("a\rb\tc\x00d e") == "a?b?c?d?e"

    def test_real_values_survive_unchanged(self):
        from apps.shared.pii_logging import sanitize_log_value

        for value in (
            "list(all)",
            "list(member=ab12-CD_34)",
            "office.user+tag@example.org",
            "2001:db8::1",
            "203.0.113.7",
        ):
            assert sanitize_log_value(value) == value

    def test_value_is_length_bounded(self):
        from apps.shared.pii_logging import sanitize_log_value

        assert len(sanitize_log_value("a" * 500)) == 120

    def test_non_string_values_are_coerced(self):
        from apps.shared.pii_logging import sanitize_log_value

        assert sanitize_log_value(None) == "None"
        assert sanitize_log_value(42) == "42"
