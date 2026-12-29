"""Tests for ``MemberViewSet.emails`` — per-member EmailLog projection
powering the office UI's "Sent emails" modal.

Coverage:
  * happy path: returns this member's EmailLog rows, newest-first
  * scoping: rows for OTHER members never leak into this member's view
  * empty-email member returns []
  * permission gating: member role 403, anon 401/403
"""

from __future__ import annotations

import datetime

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.commissioning.tests.factories import (
    JasminUserFactory,
    MemberFactory,
    SubscriptionFactory,
)
from apps.notifications.models import EmailLog


def _log(recipient: str, purpose: str, **fields: object) -> EmailLog:
    return EmailLog.objects.create(
        recipient=recipient,
        purpose=purpose,
        **{"subject": "x", "template": "t", "status": "sent", **fields},
    )


def _url(member_id: str) -> str:
    return f"/api/commissioning/members/{member_id}/emails/"


@pytest.mark.django_db
class TestMemberEmailsAction:
    def test_returns_only_this_members_logs(self, tenant, api_client):
        target = MemberFactory(email="target@example.com")
        other = MemberFactory(email="other@example.com")
        _log(target.email, "accounts.application_approved")
        _log(target.email, "commissioning.invoice")
        _log(other.email, "accounts.invitation")  # noise

        response = api_client.get(_url(target.id))
        assert response.status_code == 200, response.content
        body = response.json()
        purposes = {row["purpose"] for row in body}
        assert purposes == {
            "accounts.application_approved",
            "commissioning.invoice",
        }
        assert len(body) == 2

    def test_rows_sorted_newest_first(self, tenant, api_client):
        member = MemberFactory(email="m@example.com")
        old = _log(member.email, "accounts.invitation")
        # Force created_at ordering: created_at uses auto_now_add, so
        # the second row is automatically newer.
        new = _log(member.email, "accounts.application_approved")

        response = api_client.get(_url(member.id))
        body = response.json()
        assert [row["id"] for row in body] == [new.id, old.id]

    def test_member_without_email_returns_empty_list(self, tenant, api_client):
        member = MemberFactory(email="")
        # Defensive: a stray blank-recipient EmailLog row must NOT match.
        _log("", "accounts.welcome_user")
        response = api_client.get(_url(member.id))
        assert response.status_code == 200
        assert response.json() == []

    def test_a_member_without_an_address_still_lists_its_linked_mails(
        self, tenant, api_client
    ):
        member = MemberFactory(email="")
        linked = _log(
            "old@hof.example",
            "accounts.application_approved",
            related_object_type="member",
            related_object_id=str(member.id),
        )
        _log("", "accounts.welcome_user")

        response = api_client.get(_url(member.id))

        assert [row["id"] for row in response.json()] == [linked.id]

    def test_a_mail_under_another_spelling_is_listed(self, tenant, api_client):
        member = MemberFactory(email="Anna@Hof.example")
        row = _log("anna@hof.example", "accounts.invitation")

        response = api_client.get(_url(member.id))

        assert [entry["id"] for entry in response.json()] == [row.id]

    def test_a_mail_to_the_logins_address_is_listed(self, tenant, api_client):
        user = JasminUserFactory(email="login-of-anna@hof.example")
        member = MemberFactory(user=user, email="anna-private@hof.example")
        row = _log("login-of-anna@hof.example", "accounts.password_reset")

        response = api_client.get(_url(member.id))

        assert [entry["id"] for entry in response.json()] == [row.id]

    def test_a_mail_logged_for_the_member_outlives_a_corrected_address(
        self, tenant, api_client
    ):
        member = MemberFactory(email="new@hof.example")
        row = _log(
            "old@hof.example",
            "accounts.application_approved",
            related_object_type="member",
            related_object_id=str(member.id),
        )

        response = api_client.get(_url(member.id))

        assert [entry["id"] for entry in response.json()] == [row.id]

    def test_a_shared_inbox_keeps_two_members_apart(self, tenant, api_client):
        anna = MemberFactory(email="family@hof.example")
        bert_login = JasminUserFactory(email="family@hof.example")
        bert = MemberFactory(user=bert_login, email="family@hof.example")
        annas = _log(
            "family@hof.example",
            "accounts.application_approved",
            related_object_type="member",
            related_object_id=str(anna.id),
        )
        berts = _log(
            "family@hof.example",
            "accounts.invitation",
            related_object_type="user",
            related_object_id=str(bert_login.id),
        )
        unlinked = _log("family@hof.example", "commissioning.invoice")

        annas_list = api_client.get(_url(anna.id)).json()
        berts_list = api_client.get(_url(bert.id)).json()

        assert {row["id"] for row in annas_list} == {annas.id, unlinked.id}
        assert {row["id"] for row in berts_list} == {berts.id, unlinked.id}

    def test_a_subscription_mail_belongs_to_its_member_alone(self, tenant, api_client):
        anna = MemberFactory(email="family@hof.example")
        bert = MemberFactory(email="family@hof.example")
        berts_subscription = SubscriptionFactory(member=bert)
        # Sent before Bert's address was corrected to the shared one.
        offer = _log(
            "bert.old@hof.example",
            "commissioning.waiting_list_offer",
            related_object_type="subscription",
            related_object_id=str(berts_subscription.id),
        )
        reminder = _log(
            "family@hof.example",
            "commissioning.waiting_list_offer",
            related_object_type="subscription",
            related_object_id=str(berts_subscription.id),
        )

        annas_list = api_client.get(_url(anna.id)).json()
        berts_list = api_client.get(_url(bert.id)).json()

        assert annas_list == []
        assert {row["id"] for row in berts_list} == {offer.id, reminder.id}

    def test_a_login_of_no_other_member_follows_the_address(self, tenant, api_client):
        """A staff login unlinked from the member, or one that never had a
        member, is nobody else's: its mails to the member's address stay
        listed."""
        member = MemberFactory(email="anna@hof.example")
        staff_login = JasminUserFactory(email="anna@hof.example")
        invitation = _log(
            "anna@hof.example",
            "accounts.invitation",
            related_object_type="user",
            related_object_id=str(staff_login.id),
        )

        response = api_client.get(_url(member.id))

        assert [row["id"] for row in response.json()] == [invitation.id]

    def test_projects_audit_relevant_columns(self, tenant, api_client):
        member = MemberFactory(email="m@example.com")
        # ``created_at`` is auto_now_add (stamped at INSERT). Keep ``sent_at``
        # at/after it so the sent-after-created ordering holds.
        sent_at = timezone.now() + datetime.timedelta(seconds=1)
        _log(
            member.email,
            "accounts.application_approved",
            sent_at=sent_at,
            status="delivered",
            subject="Du bist drin",
        )
        response = api_client.get(_url(member.id))
        row = response.json()[0]
        assert set(row.keys()) == {
            "id",
            "purpose",
            "subject",
            "template",
            "status",
            "sent_at",
            "delivered_at",
            "created_at",
        }
        assert row["status"] == "delivered"
        assert row["subject"] == "Du bist drin"

    def test_member_role_forbidden(self, tenant, member_user):
        member = MemberFactory(email="m@example.com")
        client = APIClient()
        client.force_authenticate(user=member_user)
        response = client.get(_url(member.id))
        assert response.status_code in (401, 403)

    def test_anonymous_forbidden(self, tenant, anon_client):
        member = MemberFactory(email="m@example.com")
        response = anon_client.get(_url(member.id))
        assert response.status_code in (401, 403)
