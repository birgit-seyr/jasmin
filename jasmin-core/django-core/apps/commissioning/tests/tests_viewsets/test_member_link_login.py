"""The office links an existing member to the login that has its email address.

Only the link is set: the login keeps its password, status and other roles, the
member its admission, and no email goes out. A login with a staff or customer
role is linked only by an admin with step-up, and a rejected member only once
its application is re-opened.
"""

from __future__ import annotations

import datetime
from unittest import mock

import pytest
from auditlog.models import LogEntry
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.authz.roles import Role
from apps.commissioning.services import MemberService
from apps.commissioning.tests.conftest import make_step_up_token
from apps.commissioning.tests.factories import JasminUserFactory, MemberFactory

EMAIL = "hired.later@example.com"
ADMITTED_AT = datetime.datetime(2026, 2, 2, 9, 0, tzinfo=datetime.UTC)


def _link(client: APIClient, member):
    return client.post(f"/api/commissioning/members/{member.id}/link_login/")


def _confirmed_member(**fields):
    return MemberFactory(
        email=EMAIL,
        admin_confirmed=True,
        admin_confirmed_at=ADMITTED_AT,
        admin_confirmed_by=JasminUserFactory(roles=[Role.OFFICE]),
        entry_date=datetime.date(2026, 2, 2),
        **fields,
    )


@pytest.fixture
def admin(tenant):
    return JasminUserFactory(roles=[Role.ADMIN])


@pytest.fixture
def admin_client(admin):
    """An admin whose token carries a fresh step-up."""
    client = APIClient()
    client.force_authenticate(user=admin, token=make_step_up_token(admin))
    return client


@pytest.mark.django_db
class TestLinkingAStaffOrCustomerLogin:
    @pytest.mark.parametrize("role", [Role.OFFICE, Role.CUSTOMER])
    def test_an_admin_links_it_after_step_up(self, admin_client, role):
        login = JasminUserFactory(email=EMAIL, roles=[role], account_status="active")
        password = login.password
        member = _confirmed_member()

        resp = _link(admin_client, member)

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert resp.data["linked_user_info"]["email"] == EMAIL
        member.refresh_from_db()
        assert member.user_id == login.pk
        login.refresh_from_db()
        assert set(login.roles) == {role, Role.MEMBER}
        assert login.account_status == "active"
        assert login.password == password

    def test_the_members_admission_stays_as_it_is(self, admin_client):
        JasminUserFactory(email=EMAIL, roles=[Role.OFFICE], account_status="active")
        member = _confirmed_member()
        confirmed_by = member.admin_confirmed_by_id
        member_number = member.member_number

        resp = _link(admin_client, member)

        assert resp.status_code == status.HTTP_200_OK, resp.data
        member.refresh_from_db()
        assert member.admin_confirmed is True
        assert member.admin_confirmed_at == ADMITTED_AT
        assert member.admin_confirmed_by_id == confirmed_by
        assert member.member_number == member_number
        assert member.entry_date == datetime.date(2026, 2, 2)

    def test_an_admin_without_step_up_is_asked_for_it(self, admin):
        JasminUserFactory(email=EMAIL, roles=[Role.OFFICE])
        member = _confirmed_member()
        client = APIClient()
        client.force_authenticate(user=admin)

        resp = _link(client, member)

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "auth.step_up_required"
        member.refresh_from_db()
        assert member.user_id is None

    def test_the_office_is_refused(self, step_up_client):
        login = JasminUserFactory(email=EMAIL, roles=[Role.OFFICE])
        member = _confirmed_member()

        resp = _link(step_up_client, member)

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "member.linking_staff_login_needs_admin"
        member.refresh_from_db()
        assert member.user_id is None
        login.refresh_from_db()
        assert login.roles == [Role.OFFICE]

    def test_no_email_goes_out_and_both_changes_are_in_the_audit_log(
        self, admin_client
    ):
        login = JasminUserFactory(email=EMAIL, roles=[Role.OFFICE])
        member = _confirmed_member()

        with mock.patch.object(MemberService, "_send_email") as send_email:
            resp = _link(admin_client, member)

        assert resp.status_code == status.HTTP_200_OK, resp.data
        send_email.assert_not_called()
        for row, field in ((member, "user"), (login, "roles")):
            update = (
                LogEntry.objects.get_for_object(row)
                .filter(action=LogEntry.Action.UPDATE)
                .latest("timestamp")
            )
            assert field in update.changes


@pytest.mark.django_db
class TestLinkingAPlainLogin:
    def test_the_office_links_it(self, api_client):
        login = JasminUserFactory(email=EMAIL, roles=[], account_status="active")
        member = _confirmed_member()

        resp = _link(api_client, member)

        assert resp.status_code == status.HTTP_200_OK, resp.data
        member.refresh_from_db()
        assert member.user_id == login.pk

    def test_a_pending_member_stays_pending(self, api_client):
        login = JasminUserFactory(email=EMAIL, roles=[], account_status="active")
        # A trial member needs no coop shares, so nothing but the link's own
        # rule keeps it from being confirmed.
        member = MemberFactory(email=EMAIL, is_trial=True)

        resp = _link(api_client, member)

        assert resp.status_code == status.HTTP_200_OK, resp.data
        member.refresh_from_db()
        assert member.user_id == login.pk
        assert member.admin_confirmed is False

    def test_a_rejected_member_is_linked_once_the_application_is_reopened(
        self, api_client
    ):
        login = JasminUserFactory(email=EMAIL, roles=[], account_status="active")
        member = MemberFactory(email=EMAIL, admin_rejected_at=timezone.now())

        refused = _link(api_client, member)

        assert refused.status_code == status.HTTP_409_CONFLICT
        assert refused.data["code"] == "member.linking_rejected_member"
        member.refresh_from_db()
        assert member.user_id is None
        assert member.admin_rejected_at is not None

        reopened = api_client.post(f"/api/commissioning/members/{member.id}/reopen/")
        assert reopened.status_code == status.HTTP_200_OK, reopened.data
        resp = _link(api_client, member)
        assert resp.status_code == status.HTTP_200_OK, resp.data
        member.refresh_from_db()
        assert member.user_id == login.pk

    def test_a_departed_member_keeps_the_exit(self, api_client):
        login = JasminUserFactory(email=EMAIL, roles=[], account_status="active")
        cancelled_at = datetime.datetime(2026, 3, 2, 9, 0, tzinfo=datetime.UTC)
        member = _confirmed_member(
            cancelled_at=cancelled_at,
            cancelled_effective_at=datetime.date(2026, 12, 31),
        )

        resp = _link(api_client, member)

        assert resp.status_code == status.HTTP_200_OK, resp.data
        member.refresh_from_db()
        assert member.user_id == login.pk
        assert member.cancelled_at == cancelled_at
        assert member.cancelled_effective_at == datetime.date(2026, 12, 31)

    def test_a_login_of_another_member_is_refused(self, api_client):
        login = JasminUserFactory(email=EMAIL, account_status="active")
        holder = MemberFactory(email=EMAIL, user=login)
        member = _confirmed_member()

        resp = _link(api_client, member)

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "member.user_already_linked"
        holder.refresh_from_db()
        assert holder.user_id == login.pk

    def test_a_member_with_a_login_is_refused(self, api_client):
        own_login = JasminUserFactory(
            email="typo@example.com", account_status="pending_invitation"
        )
        JasminUserFactory(email=EMAIL, roles=[], account_status="active")
        member = _confirmed_member(user=own_login)

        resp = _link(api_client, member)

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "member.user_already_linked"
        member.refresh_from_db()
        assert member.user_id == own_login.pk

    def test_an_inactive_login_is_refused(self, api_client):
        JasminUserFactory(email=EMAIL, roles=[], account_status="inactive")
        member = _confirmed_member()

        resp = _link(api_client, member)

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "member.user_in_blocked_status"

    def test_a_member_without_an_address_is_refused(self, api_client):
        member = MemberFactory(email=None)

        resp = _link(api_client, member)

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "member.no_email"

    def test_an_address_without_a_login_is_refused(self, api_client):
        member = _confirmed_member()

        resp = _link(api_client, member)

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "member.no_login_for_email"
