"""Requests handled for a member, a reseller or a login.

Someone without a login, or who asks by letter, email, phone or in person,
can't use the self-service GDPR endpoints. The office erases them (Art. 17)
or exports their data (Art. 15) keyed by the member or reseller record; an
admin does it for a login that belongs to neither:

  - ``POST /api/gdpr/admin/members/<id>/erase/``
  - ``POST /api/gdpr/admin/resellers/<id>/erase/``
  - ``POST /api/gdpr/admin/users/<id>/erase/``
  - ``GET  /api/gdpr/admin/members/<id>/subject-access/``
  - ``GET  /api/gdpr/admin/resellers/<id>/subject-access/``
  - ``GET  /api/gdpr/admin/users/<id>/subject-access/``

Erasing files a ``DeletionRequest`` recording who filed it and how the
person asked, then runs it; when retention obligations block it, the request
waits in the pending inbox instead.
"""

from __future__ import annotations

import datetime
from unittest import mock

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import JasminUser
from apps.commissioning.models import UserInvitation
from apps.commissioning.models.choices import InvitationStatus
from apps.commissioning.tests.conftest import make_step_up_token
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    JasminUserFactory,
    MemberFactory,
    ResellerFactory,
)
from apps.gdpr.models import DeletionLog, DeletionRequest, DeletionRequestState
from apps.gdpr.services import GDPRService
from apps.gdpr.services.subjects import ErasureSubject


def _admin_client(*, step_up: bool = True, roles=("admin",)):
    admin = JasminUserFactory(roles=list(roles))
    client = APIClient()
    token = make_step_up_token(admin) if step_up else None
    client.force_authenticate(user=admin, token=token)
    return client, admin


def _erase_member(client, member, channel="letter"):
    return client.post(
        reverse("gdpr-admin-erase-member", args=[member.pk]),
        {"channel": channel},
        format="json",
    )


@pytest.mark.django_db
class TestEraseMember:
    def test_erases_a_member_without_a_login_and_records_the_request(self, tenant):
        client, admin = _admin_client()
        member = MemberFactory(
            user=None, first_name="Paper", email="paper@example.com", address="Weg 1"
        )

        response = _erase_member(client, member, channel="letter")

        assert response.status_code == 200, response.content
        assert response.json()["state"] == DeletionRequestState.EXECUTED
        member.refresh_from_db()
        assert member.first_name == "Gelöscht"
        assert member.email is None
        assert member.address is None
        request = DeletionRequest.objects.get(pk=response.json()["request_id"])
        assert request.member_id == member.pk
        assert request.user_id is None
        assert request.channel == "letter"
        assert request.requested_by_id == admin.pk
        assert request.requested_email == "paper@example.com"
        assert request.deletion_log.member_pk == member.pk

    def test_a_member_with_a_login_is_erased_with_it(self, tenant):
        client, _ = _admin_client()
        user = JasminUserFactory(email="login@example.com")
        member = MemberFactory(user=user)

        response = _erase_member(client, member, channel="phone")

        assert response.status_code == 200, response.content
        user.refresh_from_db()
        assert user.email.endswith("@deleted.invalid")
        request = DeletionRequest.objects.get(pk=response.json()["request_id"])
        assert (request.user_id, request.member_id) == (user.pk, member.pk)

    def test_tells_a_member_with_an_email_that_it_is_done(self, tenant):
        client, _ = _admin_client()
        member = MemberFactory(user=None, email="told@example.com")

        with mock.patch(
            "apps.shared.tenants.email_service.EmailService.send_email",
            return_value=True,
        ) as send_email:
            _erase_member(client, member)

        kwargs = send_email.call_args.kwargs
        assert kwargs["slug"] == "gdpr.deletion_approved"
        assert kwargs["to_emails"] == ["told@example.com"]

    def test_sends_nothing_to_a_member_without_an_email(self, tenant):
        client, _ = _admin_client()
        member = MemberFactory(user=None, email=None)

        with mock.patch(
            "apps.shared.tenants.email_service.EmailService.send_email",
            return_value=True,
        ) as send_email:
            response = _erase_member(client, member)

        assert response.status_code == 200
        assert not send_email.called

    def test_a_retention_block_leaves_the_request_pending_in_the_inbox(self, tenant):
        client, _ = _admin_client()
        member = MemberFactory(user=None, first_name="Holder")
        CoopShareFactory(member=member)

        response = _erase_member(client, member)

        assert response.status_code == 409
        body = response.json()
        assert body["code"] == "gdpr.retention_active"
        assert body["details"]["blocker_codes"] == [
            {"code": "open_coop_shares", "count": 1}
        ]
        assert body["details"]["reasons"] == [
            "1 open CoopShare(s) (GenG §5: cancel before anonymisation)"
        ]
        member.refresh_from_db()
        assert member.first_name == "Holder"
        request = DeletionRequest.objects.get(pk=body["details"]["request_id"])
        assert request.state == DeletionRequestState.PENDING_ADMIN

        inbox = client.get(reverse("gdpr-admin-pending-deletions")).json()["pending"]
        (row,) = [row for row in inbox if row["id"] == request.pk]
        assert row["member_id"] == member.pk
        assert row["channel"] == "letter"
        assert row["subject_label"] == str(member)
        assert row["blockers"] == body["details"]["reasons"]
        assert row["blocker_codes"] == body["details"]["blocker_codes"]

    def test_the_pending_request_runs_once_the_block_is_gone(self, tenant):
        client, _ = _admin_client()
        member = MemberFactory(user=None, first_name="Later")
        share = CoopShareFactory(member=member)
        request_id = _erase_member(client, member).json()["details"]["request_id"]
        share.delete()

        response = client.post(
            reverse("gdpr-admin-approve-deletion", args=[request_id])
        )

        assert response.status_code == 200, response.content
        member.refresh_from_db()
        assert member.first_name == "Gelöscht"

    def test_a_new_request_supersedes_the_open_one(self, tenant):
        client, _ = _admin_client()
        member = MemberFactory(user=None)
        CoopShareFactory(member=member)
        first = _erase_member(client, member).json()["details"]["request_id"]

        second = _erase_member(client, member, channel="email").json()

        assert DeletionRequest.objects.get(pk=first).state == (
            DeletionRequestState.CANCELLED
        )
        assert DeletionRequest.objects.get(
            pk=second["details"]["request_id"]
        ).state == (DeletionRequestState.PENDING_ADMIN)

    def test_an_erased_member_is_refused(self, tenant):
        client, _ = _admin_client()
        member = MemberFactory(user=None)
        _erase_member(client, member)

        response = _erase_member(client, member)

        assert response.status_code == 409
        assert response.json()["code"] == "gdpr.subject_already_erased"

    @pytest.mark.parametrize("channel", ["", "self_service", "fax", None, ["letter"]])
    def test_the_channel_must_be_one_the_office_can_record(self, tenant, channel):
        client, _ = _admin_client()
        member = MemberFactory(user=None, first_name="Kept")

        response = _erase_member(client, member, channel=channel)

        assert response.status_code == 400
        assert response.json()["code"] == "gdpr.invalid_channel"
        member.refresh_from_db()
        assert member.first_name == "Kept"

    def test_an_unknown_member_is_not_found(self, tenant):
        client, _ = _admin_client()

        response = client.post(
            reverse("gdpr-admin-erase-member", args=["NoSuChMeMbEr"]),
            {"channel": "letter"},
            format="json",
        )

        assert response.status_code == 404

    def test_needs_a_fresh_step_up(self, tenant):
        client, _ = _admin_client(step_up=False)
        member = MemberFactory(user=None, first_name="Kept")

        response = _erase_member(client, member)

        assert response.status_code == 403
        member.refresh_from_db()
        assert member.first_name == "Kept"

    @pytest.mark.parametrize("role", ["office", "management"])
    def test_the_office_and_the_management_erase_too(self, tenant, role):
        client, _ = _admin_client(roles=(role,))
        member = MemberFactory(user=JasminUserFactory(roles=["member"]))

        response = _erase_member(client, member)

        assert response.status_code == 200, response.content
        member.refresh_from_db()
        assert member.first_name == "Gelöscht"

    @pytest.mark.parametrize("role", ["staff", "gardener", "member"])
    def test_is_refused_below_the_office(self, tenant, role):
        client, _ = _admin_client(roles=(role,))
        member = MemberFactory(user=None, first_name="Kept")

        response = _erase_member(client, member)

        assert response.status_code == 403
        assert not DeletionRequest.objects.filter(member=member).exists()
        member.refresh_from_db()
        assert member.first_name == "Kept"


@pytest.mark.django_db
class TestLoginAboveTheCaller:
    """A login with the admin role is erased by an admin only, one with the
    management role by the management or an admin."""

    REFUSED = [
        ("office", ["member", "admin"], "gdpr.erasure_needs_admin"),
        ("management", ["member", "admin"], "gdpr.erasure_needs_admin"),
        ("office", ["member", "management"], "gdpr.erasure_needs_management"),
    ]

    @staticmethod
    def _member_with_login(roles):
        return MemberFactory(first_name="Kept", user=JasminUserFactory(roles=roles))

    @pytest.mark.parametrize("role,login_roles,code", REFUSED)
    def test_the_refused_erasure_waits_in_the_inbox(
        self, tenant, role, login_roles, code
    ):
        client, _ = _admin_client(roles=(role,))
        member = self._member_with_login(login_roles)

        response = _erase_member(client, member)

        assert response.status_code == 403
        assert response.json()["code"] == code
        member.refresh_from_db()
        member.user.refresh_from_db()
        assert member.first_name == "Kept"
        assert member.user.is_active is True
        request = DeletionRequest.objects.get(member=member)
        assert request.state == DeletionRequestState.PENDING_ADMIN
        assert request.admin_confirmed_by_id is None

    def test_the_persons_own_waiting_request_keeps_its_date(self, tenant):
        client, _ = _admin_client(roles=("office",))
        member = self._member_with_login(["member", "admin"])
        own_request = GDPRService.file_deletion_for_subject(
            ErasureSubject.of_member(member), admin_user=member.user, channel="letter"
        )

        response = _erase_member(client, member)

        assert response.status_code == 403
        assert response.json()["code"] == "gdpr.erasure_needs_admin"
        assert list(DeletionRequest.objects.filter(member=member)) == [own_request]
        requested_at = own_request.requested_at
        own_request.refresh_from_db()
        assert own_request.state == DeletionRequestState.PENDING_ADMIN
        assert own_request.requested_at == requested_at

    def test_a_request_the_office_files_keeps_the_date_of_the_persons_own(self, tenant):
        _, caller = _admin_client(roles=("office",))
        member = self._member_with_login(["member"])
        own_request = GDPRService.confirm_deletion_token(
            str(GDPRService.request_deletion(member.user).token)
        )
        asked_at = timezone.now() - datetime.timedelta(days=20)
        DeletionRequest.objects.filter(pk=own_request.pk).update(requested_at=asked_at)

        filed = GDPRService.file_deletion_for_subject(
            ErasureSubject.of_member(member), admin_user=caller, channel="letter"
        )

        own_request.refresh_from_db()
        filed.refresh_from_db()
        assert own_request.state == DeletionRequestState.CANCELLED
        assert filed.state == DeletionRequestState.PENDING_ADMIN
        assert filed.requested_at == asked_at
        # The person sees the request that counts, not the one it replaced.
        client = APIClient()
        client.force_authenticate(user=member.user)
        status = client.get(reverse("gdpr-my-deletion-status")).json()
        assert status["state"] == "pending_admin"

    def test_an_own_request_never_confirmed_gives_way_to_the_letter(self, tenant):
        """The inbox doesn't show it, so the letter has to be recorded."""
        client, caller = _admin_client(roles=("office",))
        member = self._member_with_login(["member", "admin"])
        unconfirmed = GDPRService.request_deletion(member.user)

        response = _erase_member(client, member)

        assert response.status_code == 403
        assert response.json()["code"] == "gdpr.erasure_needs_admin"
        unconfirmed.refresh_from_db()
        assert unconfirmed.state == DeletionRequestState.CANCELLED
        letter = DeletionRequest.objects.get(
            user=member.user, state=DeletionRequestState.PENDING_ADMIN
        )
        assert (letter.channel, letter.requested_by_id) == ("letter", caller.pk)

    @pytest.mark.parametrize("role,login_roles,code", REFUSED)
    def test_their_data_is_not_exported_either(self, tenant, role, login_roles, code):
        client, _ = _admin_client(roles=(role,))
        member = self._member_with_login(login_roles)
        reseller = ResellerFactory(linked_user=JasminUserFactory(roles=login_roles))

        answers = [
            client.get(reverse("gdpr-admin-member-subject-access", args=[member.pk])),
            client.get(
                reverse("gdpr-admin-reseller-subject-access", args=[reseller.pk])
            ),
        ]

        for answer in answers:
            assert (answer.status_code, answer.json()["code"]) == (403, code)

    def test_an_admin_exports_an_admins_data(self, tenant):
        client, _ = _admin_client(roles=("admin",))
        member = self._member_with_login(["member", "admin"])

        response = client.get(
            reverse("gdpr-admin-member-subject-access", args=[member.pk])
        )

        assert response.status_code == 200, response.content

    @pytest.mark.parametrize("role,login_roles,code", REFUSED)
    def test_a_waiting_request_is_neither_previewed_nor_decided(
        self, tenant, role, login_roles, code
    ):
        client, caller = _admin_client(roles=(role,))
        member = self._member_with_login(login_roles)
        request = GDPRService.file_deletion_for_subject(
            ErasureSubject.of_member(member), admin_user=caller, channel="letter"
        )

        answers = [
            client.get(
                reverse("gdpr-admin-preview-pending-deletion", args=[request.pk])
            ),
            client.get(reverse("gdpr-admin-preview-deletion", args=[member.user_id])),
            client.post(reverse("gdpr-admin-approve-deletion", args=[request.pk])),
            client.post(
                reverse("gdpr-admin-reject-deletion", args=[request.pk]),
                {"reason": "Not now"},
                format="json",
            ),
        ]

        for answer in answers:
            assert (answer.status_code, answer.json()["code"]) == (403, code)
        request.refresh_from_db()
        assert request.state == DeletionRequestState.PENDING_ADMIN

    def test_an_admin_rejects_an_admins_request(self, tenant):
        client, admin = _admin_client(roles=("admin",))
        member = self._member_with_login(["member", "admin"])
        request = GDPRService.file_deletion_for_subject(
            ErasureSubject.of_member(member), admin_user=admin, channel="letter"
        )

        response = client.post(
            reverse("gdpr-admin-reject-deletion", args=[request.pk]),
            {"reason": "Withdrawn by phone"},
            format="json",
        )

        assert response.status_code == 200, response.content
        request.refresh_from_db()
        assert request.state == DeletionRequestState.REJECTED

    def test_a_reseller_with_such_a_login_is_refused_as_well(self, tenant):
        client, _ = _admin_client(roles=("office",))
        reseller = ResellerFactory(linked_user=JasminUserFactory(roles=["admin"]))

        response = client.post(
            reverse("gdpr-admin-erase-reseller", args=[reseller.pk]),
            {"channel": "email"},
            format="json",
        )

        assert response.status_code == 403
        assert response.json()["code"] == "gdpr.erasure_needs_admin"

    @pytest.mark.parametrize(
        "role,login_roles",
        [
            ("admin", ["member", "admin"]),
            ("admin", ["member", "management"]),
            ("management", ["member", "management"]),
            ("office", ["member", "office"]),
        ],
    )
    def test_the_same_role_or_a_higher_one_erases_it(self, tenant, role, login_roles):
        client, _ = _admin_client(roles=(role,))
        member = self._member_with_login(login_roles)
        login = member.user
        request = GDPRService.file_deletion_for_subject(
            ErasureSubject.of_member(member),
            admin_user=JasminUserFactory(roles=["office"]),
            channel="letter",
        )

        preview = client.get(
            reverse("gdpr-admin-preview-pending-deletion", args=[request.pk])
        )
        approval = client.post(
            reverse("gdpr-admin-approve-deletion", args=[request.pk])
        )

        assert preview.status_code == 200, preview.content
        assert approval.status_code == 200, approval.content
        login.refresh_from_db()
        assert login.email.endswith("@deleted.invalid")


@pytest.mark.django_db
class TestEraseReseller:
    def test_erases_a_reseller_without_a_login(self, tenant):
        client, admin = _admin_client()
        reseller = ResellerFactory(invoice_email="billing@shop.example")

        response = client.post(
            reverse("gdpr-admin-erase-reseller", args=[reseller.pk]),
            {"channel": "email"},
            format="json",
        )

        assert response.status_code == 200, response.content
        reseller.refresh_from_db()
        assert reseller.name_for_member_pages == "Gelöscht"
        assert reseller.invoice_email is None
        assert reseller.contact.email is None
        request = DeletionRequest.objects.get(pk=response.json()["request_id"])
        assert (request.reseller_id, request.channel) == (reseller.pk, "email")
        assert DeletionLog.objects.filter(reseller_pk=reseller.pk).exists()

    @pytest.mark.parametrize("hosts_a_station", [True, False])
    def test_says_whether_the_contact_stays_for_a_station(
        self, tenant, hosts_a_station
    ):
        from apps.commissioning.models import DeliveryStation

        client, admin = _admin_client()
        reseller = ResellerFactory()
        if hosts_a_station:
            DeliveryStation.objects.create(contact=reseller.contact, short_name="Hof")

        response = client.post(
            reverse("gdpr-admin-erase-reseller", args=[reseller.pk]),
            {"channel": "email"},
            format="json",
        )

        assert response.status_code == 200, response.content
        assert response.json()["contact_kept_for_station"] is hosts_a_station


@pytest.mark.django_db
class TestOfficeSubjectAccess:
    def test_exports_a_member_without_a_login(self, tenant):
        client, _ = _admin_client()
        member = MemberFactory(user=None, first_name="Asked", email="asked@example.com")

        response = client.get(
            reverse("gdpr-admin-member-subject-access", args=[member.pk])
        )

        assert response.status_code == 200, response.content
        bundle = response.json()
        assert bundle["account"] is None
        assert bundle["subject"] == {
            "user_id": None,
            "member_id": member.pk,
            "reseller_id": None,
            "email": "asked@example.com",
        }
        assert bundle["member"]["first_name"] == "Asked"

    def test_lists_the_requests_the_office_filed_for_the_member(self, tenant):
        client, admin = _admin_client()
        member = MemberFactory(user=None)
        CoopShareFactory(member=member)
        GDPRService.file_deletion_for_subject(
            ErasureSubject.of_member(member), admin_user=admin, channel="letter"
        )

        bundle = client.get(
            reverse("gdpr-admin-member-subject-access", args=[member.pk])
        ).json()

        assert [row["state"] for row in bundle["deletion_requests"]] == [
            DeletionRequestState.PENDING_ADMIN
        ]

    def test_exports_a_reseller(self, tenant):
        client, _ = _admin_client()
        reseller = ResellerFactory()

        response = client.get(
            reverse("gdpr-admin-reseller-subject-access", args=[reseller.pk])
        )

        assert response.status_code == 200, response.content
        assert response.json()["reseller"]["reseller_id"] == reseller.pk

    def test_needs_a_fresh_step_up(self, tenant):
        client, _ = _admin_client(step_up=False)
        member = MemberFactory(user=None)

        response = client.get(
            reverse("gdpr-admin-member-subject-access", args=[member.pk])
        )

        assert response.status_code == 403

    @pytest.mark.parametrize(
        "role,status", [("office", 200), ("management", 200), ("staff", 403)]
    )
    def test_is_open_to_the_office_and_the_management(self, tenant, role, status):
        client, _ = _admin_client(roles=(role,))

        answers = [
            client.get(
                reverse(
                    "gdpr-admin-member-subject-access",
                    args=[MemberFactory(user=None).pk],
                )
            ),
            client.get(
                reverse(
                    "gdpr-admin-reseller-subject-access", args=[ResellerFactory().pk]
                )
            ),
        ]

        assert [answer.status_code for answer in answers] == [status, status]

    def test_the_self_service_export_keeps_its_shape(self, tenant):
        user = JasminUserFactory(email="self@example.com")
        MemberFactory(user=user)
        client = APIClient()
        client.force_authenticate(user=user)

        bundle = client.get(reverse("gdpr-my-data")).json()

        assert bundle["subject"] == {"user_id": user.pk, "email": "self@example.com"}
        assert bundle["account"]["email"] == "self@example.com"


@pytest.mark.django_db
class TestLoginWithoutMemberOrReseller:
    @staticmethod
    def _erase(client, user_id, channel="letter"):
        return client.post(
            reverse("gdpr-admin-erase-user", args=[user_id]),
            {"channel": channel},
            format="json",
        )

    @staticmethod
    def _export(client, user_id):
        return client.get(reverse("gdpr-admin-user-subject-access", args=[user_id]))

    def test_an_admin_erases_a_former_employees_login(self, tenant):
        client, admin = _admin_client()
        login = JasminUserFactory(roles=["gardener"], email="gone@example.com")

        response = self._erase(client, login.pk, channel="email")

        assert response.status_code == 200, response.content
        login.refresh_from_db()
        assert login.email == f"deleted_{login.pk}@deleted.invalid"
        assert login.first_name == "Gelöscht"
        assert login.roles == []
        assert login.is_active is False
        request = DeletionRequest.objects.get(pk=response.json()["request_id"])
        assert request.state == DeletionRequestState.EXECUTED
        assert (request.user_id, request.member_id, request.reseller_id) == (
            login.pk,
            None,
            None,
        )
        assert (request.channel, request.requested_by_id) == ("email", admin.pk)
        assert request.requested_email == "gone@example.com"
        assert request.deletion_log.user_pk == login.pk

    def test_an_invitation_nobody_accepted_goes_with_its_login(self, tenant):
        client, _ = _admin_client()
        login = JasminUserFactory(
            roles=["staff"], account_status="pending_invitation", is_active=False
        )
        invitation = UserInvitation.objects.create(
            user=login, email=login.email, status=InvitationStatus.SENT
        )

        response = self._erase(client, login.pk)

        assert response.status_code == 200, response.content
        login.refresh_from_db()
        invitation.refresh_from_db()
        assert login.first_name == "Gelöscht"
        assert login.account_status == "inactive"
        assert invitation.email == f"deleted_{login.pk}@deleted.invalid"
        assert invitation.status == InvitationStatus.CANCELLED

    def test_a_members_login_keeps_the_members_retention_blocks(self, tenant):
        client, _ = _admin_client()
        member = MemberFactory(user=JasminUserFactory(roles=["member"]))
        CoopShareFactory(member=member)

        response = self._erase(client, member.user_id)

        assert response.status_code == 409
        assert response.json()["code"] == "gdpr.retention_active"

    def test_the_last_active_admin_is_not_erased(self, tenant):
        client, admin = _admin_client()
        for other in JasminUser.objects.filter(
            roles__contains=["admin"], is_active=True
        ).exclude(pk=admin.pk):
            other.account_status = "inactive"
            other.save(update_fields=["account_status"])
        email = admin.email

        response = self._erase(client, admin.pk)

        assert response.status_code == 400
        assert response.json()["code"] == "admin_user.last_active_admin"
        admin.refresh_from_db()
        assert admin.email == email
        assert admin.is_active is True

    def test_an_erased_login_is_refused(self, tenant):
        client, _ = _admin_client()
        login = JasminUserFactory(roles=["staff"])
        self._erase(client, login.pk)

        response = self._erase(client, login.pk)

        assert response.status_code == 409
        assert response.json()["code"] == "gdpr.subject_already_erased"

    def test_an_admin_exports_its_data(self, tenant):
        client, _ = _admin_client()
        login = JasminUserFactory(roles=["gardener"], email="asked@example.com")

        response = self._export(client, login.pk)

        assert response.status_code == 200, response.content
        bundle = response.json()
        assert bundle["subject"] == {
            "user_id": login.pk,
            "member_id": None,
            "reseller_id": None,
            "email": "asked@example.com",
        }
        assert bundle["account"]["email"] == "asked@example.com"
        assert (bundle["member"], bundle["reseller"]) == (None, None)

    @pytest.mark.parametrize(
        "role", ["office", "management", "staff", "gardener", "member"]
    )
    def test_is_refused_below_an_admin(self, tenant, role):
        client, _ = _admin_client(roles=(role,))
        login = JasminUserFactory(roles=["staff"], first_name="Kept")

        answers = [self._erase(client, login.pk), self._export(client, login.pk)]

        assert [answer.status_code for answer in answers] == [403, 403]
        assert not DeletionRequest.objects.filter(user=login).exists()
        login.refresh_from_db()
        assert login.first_name == "Kept"

    def test_needs_a_fresh_step_up(self, tenant):
        client, _ = _admin_client(step_up=False)
        login = JasminUserFactory(roles=["staff"], first_name="Kept")

        answers = [self._erase(client, login.pk), self._export(client, login.pk)]

        assert [answer.status_code for answer in answers] == [403, 403]
        login.refresh_from_db()
        assert login.first_name == "Kept"

    def test_an_unknown_login_is_not_found(self, tenant):
        client, _ = _admin_client()

        answers = [
            self._erase(client, "NoSuChLoGiN0"),
            self._export(client, "NoSuChLoGiN0"),
        ]

        assert [answer.status_code for answer in answers] == [404, 404]


@pytest.mark.django_db
class TestDecidedInbox:
    def test_shows_how_the_person_asked(self, tenant):
        client, _ = _admin_client()
        member = MemberFactory(user=None)
        request_id = _erase_member(client, member, channel="in_person").json()[
            "request_id"
        ]

        rows = client.get(reverse("gdpr-admin-decided-deletions")).json()

        (row,) = [row for row in rows if row["id"] == request_id]
        assert row["channel"] == "in_person"
        assert row["state"] == DeletionRequestState.EXECUTED
