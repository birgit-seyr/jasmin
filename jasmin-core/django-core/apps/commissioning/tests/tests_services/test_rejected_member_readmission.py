"""A rejected member stays rejected until the office re-opens their
application or re-invites them.

A member, subscription or coop-share confirm refuses a rejected member, also when
the caller still holds the row from before the reject. Re-opening the
application makes the member pending again, to be confirmed the normal way,
and leaves the rejected subscriptions and the deactivated login as they are.
A new invitation re-admits the member too: accepting it confirms the member,
and a confirm lifts the rejection, while an invitation from before the
rejection stays refused. A migration clears the stamp of every confirmed row.
Re-sending a login email repeats the invitation it replaces, so a public
self-registration's re-sent email confirms nobody.
"""

from __future__ import annotations

import importlib
from unittest import mock

import pytest
from django.apps import apps as django_apps
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from apps.authz.roles import Role
from apps.commissioning.errors import MemberAlreadyRejected
from apps.commissioning.models import Member, UserInvitation
from apps.commissioning.models.choices import InvitationStatus
from apps.commissioning.services.member_service import MemberService
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    JasminUserFactory,
    MemberFactory,
    SubscriptionFactory,
)
from apps.shared.errors import InvitationNotAcceptable
from apps.shared.invitations import (
    accept_invitation,
    create_user_with_invitation,
    resend_invitation,
)

PASSWORD = "N3wPass!Long123"

stamp_migration = importlib.import_module(
    "apps.commissioning.migrations.0036_clear_rejection_stamps_of_confirmed_rows"
)


def _invited_applicant(office, *, names_member: bool):
    """An applicant with a login waiting for its invitation. An office
    invitation names the member; a public self-registration's names none."""
    member = MemberFactory(
        user=None,
        email="applicant@example.org",
        admin_confirmed=False,
        is_trial=False,
    )
    with mock.patch("apps.shared.invitations._send_invitation_email"):
        user, invitation = create_user_with_invitation(
            email=member.email,
            first_name="Pat",
            last_name="Pending",
            roles=[Role.MEMBER],
            member=member if names_member else None,
            created_by=office if names_member else None,
        )
    if not names_member:
        member.user = user
        member.save(update_fields=["user"])
    return member, user, invitation


@pytest.mark.django_db
class TestConfirmingARejectedMember:
    def test_a_member_confirm_is_refused(self, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, _user, _invitation = _invited_applicant(office, names_member=True)
        read_before_the_reject = Member.objects.get(pk=member.pk)
        MemberService().reject_and_notify(member, admin_user=office, reason=None)

        with pytest.raises(MemberAlreadyRejected):
            MemberService().confirm_and_notify(
                read_before_the_reject, admin_user=office
            )

        member.refresh_from_db()
        assert member.admin_confirmed is False
        assert member.admin_rejected_at is not None

    def test_a_subscription_confirm_does_not_admit_the_member(self, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, _user, _invitation = _invited_applicant(office, names_member=True)
        MemberService().reject_and_notify(member, admin_user=office, reason=None)
        subscription = SubscriptionFactory(member=member)

        with pytest.raises(MemberAlreadyRejected):
            with transaction.atomic():
                subscription.confirm(admin_user=office, save=True)

        subscription.refresh_from_db()
        member.refresh_from_db()
        assert subscription.admin_confirmed is False
        assert member.admin_confirmed is False

    def test_a_coop_share_confirm_is_refused(self, api_client, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, _user, _invitation = _invited_applicant(office, names_member=True)
        MemberService().reject_and_notify(member, admin_user=office, reason=None)
        share = CoopShareFactory(member=member, admin_confirmed=False)

        response = api_client.post(
            reverse("coop_shares-confirm", kwargs={"pk": share.pk})
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["code"] == "member.already_rejected"
        share.refresh_from_db()
        member.refresh_from_db()
        assert share.admin_confirmed is False
        assert member.admin_confirmed is False

    def test_a_confirm_lifts_an_earlier_rejection(self, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member = MemberFactory(admin_confirmed=False)
        member.reject(admin_user=office, reason="incomplete", save=True)

        member.confirm(admin_user=office, save=True)

        member.refresh_from_db()
        assert member.admin_confirmed is True
        assert member.admin_rejected_at is None
        assert member.admin_rejection_reason is None

    def test_the_migration_clears_the_stamp_of_confirmed_rows_only(self, tenant):
        rejected_at = timezone.now()
        re_admitted = MemberFactory(
            admin_confirmed=True,
            admin_rejected_at=rejected_at,
            admin_rejection_reason="incomplete",
        )
        subscription = SubscriptionFactory(
            member=re_admitted, admin_confirmed=True, admin_rejected_at=rejected_at
        )
        rejected = MemberFactory(admin_confirmed=False, admin_rejected_at=rejected_at)

        stamp_migration.clear_rejection_stamps_of_confirmed_rows(django_apps, None)

        re_admitted.refresh_from_db()
        subscription.refresh_from_db()
        rejected.refresh_from_db()
        assert re_admitted.admin_rejected_at is None
        assert re_admitted.admin_rejection_reason is None
        assert subscription.admin_rejected_at is None
        assert rejected.admin_rejected_at == rejected_at


@pytest.mark.django_db
class TestReopeningARejectedApplication:
    def test_the_member_is_pending_again_and_confirms(self, api_client, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, _user, _invitation = _invited_applicant(office, names_member=True)
        MemberService().reject_and_notify(
            member, admin_user=office, reason="incomplete"
        )

        response = api_client.post(reverse("member-reopen", kwargs={"pk": member.pk}))

        assert response.status_code == status.HTTP_200_OK
        assert response.data["admin_rejected_at"] is None
        member.refresh_from_db()
        assert member.admin_rejected_at is None
        assert member.admin_rejection_reason is None
        assert member.admin_confirmed is False
        MemberService().confirm_and_notify(member, admin_user=office, notify=False)
        member.refresh_from_db()
        assert member.admin_confirmed is True

    def test_the_subscriptions_and_the_login_stay_as_they_are(self, api_client, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, user, _invitation = _invited_applicant(office, names_member=True)
        subscription = SubscriptionFactory(member=member)
        MemberService().reject_and_notify(member, admin_user=office, reason=None)

        api_client.post(reverse("member-reopen", kwargs={"pk": member.pk}))

        subscription.refresh_from_db()
        user.refresh_from_db()
        assert subscription.admin_rejected_at is not None
        assert user.account_status == "inactive"

    def test_a_member_who_is_not_rejected_is_refused(self, api_client, tenant):
        member = MemberFactory(admin_confirmed=False)

        response = api_client.post(reverse("member-reopen", kwargs={"pk": member.pk}))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["code"] == "member.not_rejected"


@pytest.mark.django_db
class TestReInvitingARejectedMember:
    def test_accepting_the_re_invite_re_admits_without_the_rejection(self, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, _user, _invitation = _invited_applicant(office, names_member=True)
        MemberService().reject_and_notify(member, admin_user=office, reason=None)

        with mock.patch("apps.shared.invitations._send_invitation_email"):
            MemberService().send_invitation(member, admin_user=office)
        re_invite = member.user.invitations.order_by("-created_at").first()
        accept_invitation(token=str(re_invite.token), password=PASSWORD)

        member.refresh_from_db()
        assert member.admin_confirmed is True
        assert member.admin_rejected_at is None

    def test_an_invitation_from_before_the_rejection_is_refused(self, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, user, invitation = _invited_applicant(office, names_member=True)
        MemberService().reject_and_notify(member, admin_user=office, reason=None)
        UserInvitation.objects.filter(pk=invitation.pk).update(
            status=InvitationStatus.SENT
        )

        with pytest.raises(InvitationNotAcceptable):
            accept_invitation(token=str(invitation.token), password=PASSWORD)

        member.refresh_from_db()
        user.refresh_from_db()
        assert member.admin_confirmed is False
        assert member.admin_rejected_at is not None
        assert user.account_status == "inactive"

    def test_accepting_after_the_login_was_unlinked_confirms_nobody(self, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, user, invitation = _invited_applicant(office, names_member=True)
        Member.objects.filter(pk=member.pk).update(user=None)

        accept_invitation(token=str(invitation.token), password=PASSWORD)

        member.refresh_from_db()
        user.refresh_from_db()
        assert user.account_status == "active"
        assert member.admin_confirmed is False


@pytest.mark.django_db
class TestReSendingALoginEmail:
    def test_a_self_registrations_re_sent_email_confirms_nobody(self, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, user, _invitation = _invited_applicant(office, names_member=False)

        with mock.patch("apps.shared.invitations._send_invitation_email"):
            re_sent = resend_invitation(user=user, created_by=office)
        accept_invitation(token=str(re_sent.token), password=PASSWORD)

        member.refresh_from_db()
        assert re_sent.member_id is None
        assert member.admin_confirmed is False

    def test_an_office_member_invitation_stays_one(self, tenant):
        office = JasminUserFactory(roles=[Role.OFFICE])
        member, user, _invitation = _invited_applicant(office, names_member=True)

        with mock.patch("apps.shared.invitations._send_invitation_email"):
            re_sent = resend_invitation(user=user, created_by=office)
        accept_invitation(token=str(re_sent.token), password=PASSWORD)

        member.refresh_from_db()
        assert re_sent.member_id == member.pk
        assert member.admin_confirmed is True
