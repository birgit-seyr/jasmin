"""Tests for the user/member status flow.

Covers:
- JasminUser.is_active stays in sync with account_status
- Login is blocked for non-active statuses with the right error message
- Self-registration creates pending_approval + Member, blocks login
- Member.confirm() flips a pending_approval user to active
- Invitation accept activates user AND auto-confirms the linked Member, which
  stays pending while its coop shares are out of range
- Member ↔ "member" role signals (post_save / pre_delete)
- pre_delete on Member auto-deactivates a user left with no roles
- Configuration → Users surface refuses the "member" role
- Configuration → Users active/inactive toggle, with whitelist enforcement
- MemberViewSet.create handles the existing-user enrolment flow
- Member.email is shareable; JasminUser.email stays unique (DB constraint)
"""

from __future__ import annotations

import datetime
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.models import JasminUser
from apps.accounts.services.auth_service import (
    AccountBlocked,
    InvalidCredentials,
    authenticate_for_tenant,
)
from apps.accounts.services.registration_service import (
    RegistrationError,
    register_public_applicant,
)
from apps.accounts.services.user_admin_service import (
    AdminUserError,
    create_user_with_invite,
    update_user_admin,
)
from apps.authz.roles import Role
from apps.commissioning.models import Member
from apps.commissioning.models.choices import InvitationStatus
from apps.commissioning.tests.conftest import make_step_up_token
from apps.commissioning.tests.factories import JasminUserFactory, MemberFactory
from apps.shared.errors import InvitationNotAcceptable
from apps.shared.invitations import (
    accept_invitation,
    create_user_with_invitation,
)
from apps.shared.tenants.models import (
    ActionRateLog,
    RateLimitedAction,
    TenantSettings,
)

# --------------------------------------------------------------------------- #
# Model-level invariants                                                       #
# --------------------------------------------------------------------------- #


class TestJasminUserStatus:
    def test_leaving_active_revokes_the_sessions(self, tenant):
        """A refresh cookie on a lost device must not come back to life when
        the deactivated login is reactivated or re-invited."""
        user = JasminUserFactory(account_status="active")
        assert user.sessions_revoked_at is None

        user.account_status = "inactive"
        user.save(update_fields=["account_status"])

        user.refresh_from_db()
        assert user.sessions_revoked_at is not None

    def test_a_login_never_active_gets_no_revoke_stamp(self, tenant):
        user = JasminUserFactory(account_status="pending_invitation")

        user.account_status = "inactive"
        user.save(update_fields=["account_status"])

        user.refresh_from_db()
        assert user.sessions_revoked_at is None

    def test_is_active_derived_from_active_status(self, tenant):
        user = JasminUserFactory(account_status="active")
        assert user.is_active is True

    @pytest.mark.parametrize(
        "status_value",
        ["pending_invitation", "pending_approval", "inactive"],
    )
    def test_is_active_false_for_non_active(self, tenant, status_value):
        user = JasminUserFactory(account_status=status_value)
        assert user.is_active is False

    def test_save_keeps_is_active_synced(self, tenant):
        user = JasminUserFactory(account_status="active")
        user.account_status = "inactive"
        user.save(update_fields=["account_status"])
        user.refresh_from_db()
        assert user.is_active is False
        assert user.account_status == "inactive"

    def test_a_stale_save_of_other_fields_leaves_a_deactivation_standing(self, tenant):
        user = JasminUserFactory(account_status="active")
        stale = JasminUser.objects.get(pk=user.pk)
        user.account_status = "inactive"
        user.save(update_fields=["account_status"])

        stale.first_name = "Renamed"
        stale.save(update_fields=["first_name"])

        user.refresh_from_db()
        assert user.first_name == "Renamed"
        assert user.account_status == "inactive"
        assert user.is_active is False

    def test_manually_setting_is_active_is_overridden(self, tenant):
        """is_active is *derived*; manual writes are clobbered by save()."""
        user = JasminUserFactory(account_status="inactive")
        user.is_active = True
        user.save()
        user.refresh_from_db()
        assert user.is_active is False

    def test_save_drops_an_unknown_role(self, tenant):
        user = JasminUserFactory()
        user.roles = ["notarealrole", Role.STAFF]
        user.save()
        user.refresh_from_db()
        assert user.roles == [Role.STAFF]

    def test_save_dedupes_roles_and_preserves_their_order(self, tenant):
        user = JasminUserFactory()
        user.roles = [Role.STAFF, Role.OFFICE, Role.STAFF]
        user.save()
        user.refresh_from_db()
        assert user.roles == [Role.STAFF, Role.OFFICE]

    def test_clean_refuses_an_unknown_role(self, tenant):
        user = JasminUserFactory()
        user.roles = ["notarealrole"]
        with pytest.raises(ValidationError) as exc:
            user.clean()
        assert "roles" in exc.value.message_dict


# --------------------------------------------------------------------------- #
# Login service                                                                #
# --------------------------------------------------------------------------- #


class TestLoginService:
    def test_active_user_can_login(self, tenant, rf):
        user = JasminUserFactory(account_status="active")
        user.set_password("S3cretPasswort!xyz")
        user.save()
        request = rf.post("/")
        result = authenticate_for_tenant(
            request=request,
            email=user.email,
            password="S3cretPasswort!xyz",
            tenant=tenant,
        )
        assert result.user.id == user.id
        assert result.access
        assert result.refresh

    def test_invalid_password_raises(self, tenant, rf):
        user = JasminUserFactory(account_status="active")
        user.set_password("right-password-XYZ123")
        user.save()
        with pytest.raises(InvalidCredentials):
            authenticate_for_tenant(
                request=rf.post("/"),
                email=user.email,
                password="wrong",
                tenant=tenant,
            )

    @pytest.mark.parametrize(
        "status_value,expected_substr",
        [
            ("pending_approval", "pending admin approval"),
            ("pending_invitation", "complete registration"),
            ("inactive", "deactivated"),
        ],
    )
    def test_blocked_statuses_have_helpful_message(
        self, tenant, rf, status_value, expected_substr
    ):
        user = JasminUserFactory(account_status=status_value)
        user.set_password("anything-XYZ123!")
        user.save()
        with pytest.raises(AccountBlocked) as exc:
            authenticate_for_tenant(
                request=rf.post("/"),
                email=user.email,
                password="anything-XYZ123!",
                tenant=tenant,
            )
        assert expected_substr.lower() in exc.value.message.lower()


# --------------------------------------------------------------------------- #
# Self-registration                                                            #
# --------------------------------------------------------------------------- #


class TestSelfRegistration:
    @pytest.fixture
    def payload(self):
        # No password: the wizard never collects one — the account is created
        # unusable-password and a set-password link is emailed on success.
        return {
            "first_name": "Selma",
            "last_name": "Selfreg",
            "email": "selma@example.com",
            "user_language": "en",
        }

    @pytest.fixture(autouse=True)
    def _email_verified(self):
        # register_public_applicant requires the address to have passed
        # the email-ownership code check first. That mechanism has its own
        # tests (TestRegistrationEmailVerification); here we stub it True so
        # these tests exercise the account/member/consent creation logic.
        from unittest.mock import patch

        with patch(
            "apps.accounts.services.email_verification_service.is_email_verified",
            return_value=True,
        ):
            yield

    def test_creates_pending_invitation_user_and_member(self, tenant, payload):
        result = register_public_applicant(data=payload, tenant=tenant)
        user = JasminUser.objects.get(email="selma@example.com")
        # No password set during the wizard — the user activates via the
        # emailed set-password link (accept_invitation), so it starts in
        # pending_invitation with an unusable password.
        assert user.account_status == "pending_invitation"
        assert user.is_active is False
        assert user.has_usable_password() is False
        # Member exists, linked, unconfirmed
        member = Member.objects.get(id=result["member_id"])
        assert member.user_id == user.id
        assert member.admin_confirmed is False
        # Signal: linked Member ⇒ member role
        assert Role.MEMBER in user.roles

    @pytest.mark.parametrize(
        ("honeypot", "acknowledged"), [("", 1), ("https://spam.example", 0)]
    )
    def test_the_application_is_acknowledged_by_email(
        self, tenant, payload, honeypot, acknowledged
    ):
        with (
            patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                return_value=True,
            ) as send,
            TestCase.captureOnCommitCallbacks(execute=True),
        ):
            register_public_applicant(
                data={**payload, "website": honeypot}, tenant=tenant
            )

        emails = [
            call.kwargs
            for call in send.call_args_list
            if call.kwargs["slug"] == "accounts.application_received"
        ]
        assert len(emails) == acknowledged
        for email in emails:
            assert email["to_emails"] == ["selma@example.com"]
            assert email["context"]["member"]["first_name"] == "Selma"

    def test_draws_on_its_own_budget_not_the_offices(self, tenant, payload):
        """A registration counts against public registration only."""

        def ledger(action):
            return ActionRateLog.objects.filter(
                tenant_schema=tenant.schema_name, action=action
            ).count()

        office_budgets = (
            RateLimitedAction.MEMBER_CREATION,
            RateLimitedAction.USER_CREATION,
        )
        before = {action: ledger(action) for action in office_budgets}
        registrations = ledger(RateLimitedAction.PUBLIC_REGISTRATION)

        register_public_applicant(data=payload, tenant=tenant)

        assert ledger(RateLimitedAction.PUBLIC_REGISTRATION) == registrations + 1
        assert {action: ledger(action) for action in office_budgets} == before

    def test_login_blocked_until_password_set(self, tenant, payload, rf):
        register_public_applicant(data=payload, tenant=tenant)
        # The pending_invitation user has no usable password yet, so login
        # fails at the credential check (before the status check — which
        # avoids leaking that the address exists). Either way: blocked until
        # they set a password via the emailed link.
        with pytest.raises(InvalidCredentials):
            authenticate_for_tenant(
                request=rf.post("/"),
                email=payload["email"],
                password="whatever-they-have-none",
                tenant=tenant,
            )

    def test_member_confirm_does_not_activate_pending_invitation(self, tenant, payload):
        # Office-confirming the membership assigns the member number but does
        # NOT flip the user active — activation is via the set-password link
        # (the confirm override only activates pending_approval users).
        register_public_applicant(data=payload, tenant=tenant)
        member = Member.objects.get(email="selma@example.com")
        admin = JasminUserFactory(roles=[Role.OFFICE])
        member.confirm(admin_user=admin, save=True)
        member.user.refresh_from_db()
        assert member.user.account_status == "pending_invitation"
        assert member.member_number is not None  # auto-assigned

    def test_email_collision_returns_generic_message(self, tenant, payload):
        JasminUserFactory(email=payload["email"])
        with pytest.raises(RegistrationError) as exc:
            register_public_applicant(data=payload, tenant=tenant)
        assert "could not register" in exc.value.message.lower()

    def test_missing_required_fields(self, tenant):
        with pytest.raises(RegistrationError) as exc:
            register_public_applicant(data={"first_name": "x"}, tenant=tenant)
        assert "missing required" in exc.value.message.lower()

    # ----- extended payload -------------------------------------------------

    def test_creates_one_coop_share_when_count_provided(self, tenant, payload):
        from apps.commissioning.models import CoopShare

        result = register_public_applicant(
            data={**payload, "coop_shares_count": 3}, tenant=tenant
        )
        member = Member.objects.get(id=result["member_id"])
        shares = CoopShare.objects.filter(member=member)
        assert shares.count() == 1
        assert int(shares.first().amount_of_coop_shares) == 3
        assert shares.first().admin_confirmed is False

    def test_coop_shares_require_contract_consent_when_published(self, tenant, payload):
        # A published COOP_CONTRACT makes contract consent mandatory server-side:
        # requesting equity without accepting it is rejected BEFORE any user /
        # member row is created (mirrors the authenticated self-subscribe gate).
        import datetime

        from apps.commissioning.models import ConsentDocument
        from apps.commissioning.models.choices import ConsentKind

        ConsentDocument.objects.create(
            kind=ConsentKind.COOP_CONTRACT,
            locale="en",
            version="v1",
            valid_from=datetime.date(2026, 1, 1),
            body="contract",
        )
        with pytest.raises(RegistrationError) as exc:
            register_public_applicant(
                data={**payload, "coop_shares_count": 3}, tenant=tenant
            )
        assert exc.value.field == "accepted_consent_documents"
        # Nothing was created — the gate fires before user/member creation.
        assert not JasminUser.objects.filter(email=payload["email"]).exists()
        assert not Member.objects.filter(email=payload["email"]).exists()

    def test_no_subscription_choice_needs_no_subscription_contract(
        self, tenant, payload
    ):
        import datetime

        from apps.commissioning.models import ConsentDocument
        from apps.commissioning.models.choices import ConsentKind

        ConsentDocument.objects.create(
            kind=ConsentKind.SUBSCRIPTION_CONTRACT,
            locale="de",
            version="v1",
            valid_from=datetime.date(2026, 1, 5),
            body="Abo-Vertrag",
        )
        result = register_public_applicant(data=payload, tenant=tenant)
        assert result["member_id"] is not None

    def test_registration_with_required_consents_accepted_succeeds(
        self, tenant, payload
    ):
        import datetime

        from apps.commissioning.models import ConsentDocument, ConsentRecord
        from apps.commissioning.models.choices import ConsentKind

        contract = ConsentDocument.objects.create(
            kind=ConsentKind.COOP_CONTRACT,
            locale="en",
            version="v1",
            valid_from=datetime.date(2026, 1, 1),
            body="contract",
        )
        privacy = ConsentDocument.objects.create(
            kind=ConsentKind.PRIVACY,
            locale="en",
            version="v1",
            valid_from=datetime.date(2026, 1, 1),
            body="privacy",
        )
        result = register_public_applicant(
            data={
                **payload,
                "coop_shares_count": 2,
                "accepted_consent_documents": {
                    ConsentKind.COOP_CONTRACT: contract.id,
                    ConsentKind.PRIVACY: privacy.id,
                },
            },
            tenant=tenant,
        )
        member = Member.objects.get(id=result["member_id"])
        assert ConsentRecord.objects.filter(member=member, document=contract).exists()
        assert ConsentRecord.objects.filter(member=member, document=privacy).exists()
        assert result["coop_shares_created"] == 1

    def test_coop_share_snapshots_configured_value(self, tenant, payload):
        """With a configured TenantSettings row — the common prod case, which other
        tests don't create — the share snapshots the whole-unit
        ``value_one_coop_share``. That value is a ``PositiveIntegerField``, so
        registration must not treat it as a ``Decimal`` (e.g. call ``.quantize()``)."""
        import datetime

        from django.utils import timezone

        from apps.commissioning.models import CoopShare
        from apps.shared.tenants.models import TenantSettings

        TenantSettings.objects.create(
            tenant=tenant,
            valid_from=timezone.now() - datetime.timedelta(seconds=1),
            value_one_coop_share=250,
        )
        result = register_public_applicant(
            data={**payload, "coop_shares_count": 2}, tenant=tenant
        )
        share = CoopShare.objects.get(member_id=result["member_id"])
        assert int(share.value_one_coop_share) == 250
        assert int(share.amount_of_coop_shares) == 2

    def test_zero_or_missing_coop_shares_creates_none(self, tenant, payload):
        from apps.commissioning.models import CoopShare

        # Explicit zero.
        result = register_public_applicant(
            data={**payload, "coop_shares_count": 0}, tenant=tenant
        )
        member = Member.objects.get(id=result["member_id"])
        assert CoopShare.objects.filter(member=member).count() == 0
        assert result["coop_shares_created"] == 0

    def test_trial_registration_makes_trial_member_without_coop_shares(
        self, tenant, payload
    ):
        # Probe-Abo signup: a trial member, no coop shares even if a count leaks
        # through.
        from apps.commissioning.models import CoopShare

        result = register_public_applicant(
            data={
                **payload,
                "is_trial": True,
                "coop_shares_count": 3,  # ignored for trials
            },
            tenant=tenant,
        )
        member = Member.objects.get(id=result["member_id"])
        assert member.is_trial is True
        assert CoopShare.objects.filter(member=member).count() == 0
        assert result["coop_shares_created"] == 0

    def test_creates_consent_records_for_accepted_documents(self, tenant, payload):
        import datetime

        from apps.commissioning.models import ConsentDocument, ConsentRecord

        privacy = ConsentDocument.objects.create(
            kind="privacy",
            locale="de",
            version="v1",
            valid_from=datetime.date(2026, 1, 1),
            body="privacy",
        )
        withdrawal = ConsentDocument.objects.create(
            kind="withdrawal",
            locale="de",
            version="v1",
            valid_from=datetime.date(2026, 1, 1),
            body="withdrawal",
        )

        result = register_public_applicant(
            data={
                **payload,
                "accepted_consent_documents": {
                    "privacy": str(privacy.id),
                    "withdrawal": str(withdrawal.id),
                },
            },
            tenant=tenant,
        )
        member = Member.objects.get(id=result["member_id"])
        records = ConsentRecord.objects.filter(member=member)
        assert records.count() == 2
        assert {r.document_id for r in records} == {privacy.id, withdrawal.id}
        assert result["consent_records_created"] == 2

    def test_registration_consent_syncs_cache_and_captures_forensics(
        self, tenant, payload
    ):
        """Registration routes consent through ConsentService.record, so the
        denormalized Member consent-cache column is synced and the forensic
        ip_address / user_agent are captured — the public web signup is where
        that provenance matters most."""
        import datetime

        from apps.commissioning.models import ConsentDocument, ConsentRecord

        privacy = ConsentDocument.objects.create(
            kind="privacy",
            locale="de",
            version="v1",
            valid_from=datetime.date(2026, 1, 1),
            body="privacy",
        )
        result = register_public_applicant(
            data={
                **payload,
                "accepted_consent_documents": {"privacy": str(privacy.id)},
            },
            tenant=tenant,
            ip_address="203.0.113.9",
            user_agent="UA/1.0",
        )
        member = Member.objects.get(id=result["member_id"])
        # Cache column synced from the ConsentRecord.
        assert member.privacy_consent is not None
        # Forensic provenance captured on the record.
        record = ConsentRecord.objects.get(member=member, document=privacy)
        assert record.ip_address == "203.0.113.9"
        assert record.user_agent == "UA/1.0"

    def test_bogus_consent_document_id_is_silently_skipped(self, tenant, payload):
        from apps.commissioning.models import ConsentRecord

        # No ConsentDocument with this id exists — should land 0 records,
        # not crash. Protects against a malicious / stale client.
        result = register_public_applicant(
            data={
                **payload,
                "accepted_consent_documents": {"privacy": "does-not-exist"},
            },
            tenant=tenant,
        )
        assert ConsentRecord.objects.filter(member_id=result["member_id"]).count() == 0
        assert result["consent_records_created"] == 0


# --------------------------------------------------------------------------- #
# Invitation accept                                                            #
# --------------------------------------------------------------------------- #


class TestInvitationAccept:
    def test_accept_activates_user(self, tenant):
        admin = JasminUserFactory(roles=[Role.OFFICE])
        with patch("apps.shared.invitations._send_invitation_email") as send_mock:
            user, invitation = create_user_with_invitation(
                email="invitee@example.com",
                first_name="Invite",
                last_name="Tee",
                roles=[Role.OFFICE],
                user_language="en",
                created_by=admin,
            )
        assert send_mock.called
        assert user.account_status == "pending_invitation"
        assert user.is_active is False

        accept_invitation(token=str(invitation.token), password="N3wPass!Long123")
        user.refresh_from_db()
        assert user.account_status == "active"
        assert user.is_active is True

    def test_accept_auto_confirms_linked_member(self, tenant):
        admin = JasminUserFactory(roles=[Role.OFFICE])
        member = MemberFactory(email="m@example.com", user=None)
        assert member.admin_confirmed is False
        with patch("apps.shared.invitations._send_invitation_email"):
            user, invitation = create_user_with_invitation(
                email="m@example.com",
                first_name="M",
                last_name="X",
                roles=[Role.MEMBER],
                user_language="en",
                member=member,
                created_by=admin,
            )
        accept_invitation(token=str(invitation.token), password="N3wPass!Long123")
        member.refresh_from_db()
        assert member.admin_confirmed is True
        assert member.admin_confirmed_by_id == admin.id
        assert member.member_number is not None
        user.refresh_from_db()
        assert user.account_status == "active"

    def test_accept_leaves_a_member_below_the_coop_share_minimum_pending(self, tenant):
        """The invitee can't add coop shares, so the login goes active and the
        member waits for the office."""
        TenantSettings.objects.create(
            tenant=tenant,
            valid_from=timezone.now() - datetime.timedelta(seconds=1),
            min_number_coop_shares=3,
            max_number_coop_shares=10,
        )
        admin = JasminUserFactory(roles=[Role.OFFICE])
        member = MemberFactory(email="short@example.com", user=None, is_trial=False)
        with patch("apps.shared.invitations._send_invitation_email"):
            user, invitation = create_user_with_invitation(
                email="short@example.com",
                first_name="S",
                last_name="Hort",
                roles=[Role.MEMBER],
                user_language="en",
                member=member,
                created_by=admin,
            )
        accept_invitation(token=str(invitation.token), password="N3wPass!Long123")
        member.refresh_from_db()
        user.refresh_from_db()
        invitation.refresh_from_db()
        assert user.account_status == "active"
        assert invitation.status == InvitationStatus.ACCEPTED
        assert member.admin_confirmed is False

    def test_accept_schedules_welcome_email(self, tenant):
        """Accepting the invitation must schedule an
        ``accounts.welcome_user`` dispatch via on_commit. The membership
        side (``application_approved``) is a different event handled
        elsewhere — we only assert the user-account welcome here.
        """
        admin = JasminUserFactory(roles=[Role.OFFICE])
        with patch("apps.shared.invitations._send_invitation_email"):
            _user, invitation = create_user_with_invitation(
                email="newcomer@example.com",
                first_name="New",
                last_name="Comer",
                roles=[Role.OFFICE],
                user_language="en",
                created_by=admin,
            )
        with patch("apps.shared.invitations._send_welcome_email") as welcome_mock:
            accept_invitation(
                token=str(invitation.token),
                password="N3wPass!Long123",
            )
        welcome_mock.assert_called_once()
        call_kwargs = welcome_mock.call_args.kwargs
        assert call_kwargs["user"].email == "newcomer@example.com"


# --------------------------------------------------------------------------- #
# Member ↔ role sync (services/member_role_sync.py via Member.save/delete)     #
# --------------------------------------------------------------------------- #


class TestMemberRoleSync:
    def test_creating_member_with_user_adds_member_role(self, tenant):
        user = JasminUserFactory(roles=[Role.STAFF])
        MemberFactory(user=user)
        user.refresh_from_db()
        assert Role.MEMBER in user.roles
        assert Role.STAFF in user.roles

    def test_deleting_member_removes_member_role(self, tenant):
        user = JasminUserFactory(roles=[Role.STAFF])
        member = MemberFactory(user=user)
        user.refresh_from_db()
        assert Role.MEMBER in user.roles
        member.delete()
        user.refresh_from_db()
        assert Role.MEMBER not in user.roles
        # Other roles untouched, user stays active
        assert Role.STAFF in user.roles
        assert user.account_status == "active"

    def test_deleting_only_member_role_deactivates_user(self, tenant):
        user = JasminUserFactory(roles=[])  # member-only via signal
        member = MemberFactory(user=user)
        user.refresh_from_db()
        assert user.roles == [Role.MEMBER]
        member.delete()
        user.refresh_from_db()
        assert user.roles == []
        assert user.account_status == "inactive"
        assert user.is_active is False

    def test_deleting_an_applicant_who_never_signed_in_deletes_the_login(self, tenant):
        """The mailed link dies with it and the address is free again."""
        user, invitation = create_user_with_invitation(
            email="applicant@example.com", first_name="A", last_name="B"
        )
        member = MemberFactory(user=user, email=user.email)

        member.delete()

        assert not JasminUser.objects.filter(email="applicant@example.com").exists()
        with pytest.raises(InvitationNotAcceptable):
            accept_invitation(token=str(invitation.token), password="Zx9!kLm2#pQr7vTy")

    def test_deleting_a_reopened_applicant_deletes_the_login_a_rejection_deactivated(
        self, tenant
    ):
        user, _invitation = create_user_with_invitation(
            email="reopened@example.com", first_name="A", last_name="B"
        )
        user.account_status = "inactive"
        user.save(update_fields=["account_status"])
        member = MemberFactory(user=user, email=user.email)

        member.delete()

        assert not JasminUser.objects.filter(email="reopened@example.com").exists()

    def test_deleting_a_member_cancels_the_open_invitations_of_a_kept_login(
        self, tenant
    ):
        user, invitation = create_user_with_invitation(
            email="kept@example.com", first_name="A", last_name="B"
        )
        JasminUser.objects.filter(pk=user.pk).update(last_login=timezone.now())
        user.refresh_from_db()
        member = MemberFactory(user=user, email=user.email)

        member.delete()

        user.refresh_from_db()
        assert user.account_status == "inactive"
        invitation.refresh_from_db()
        assert invitation.status == InvitationStatus.CANCELLED


# --------------------------------------------------------------------------- #
# Admin user surface (Configuration → Users)                                   #
# --------------------------------------------------------------------------- #


class TestAdminUserCreate:
    def test_rejects_member_role(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        with pytest.raises(AdminUserError) as exc:
            create_user_with_invite(
                data={
                    "first_name": "X",
                    "last_name": "Y",
                    "email": "x@example.com",
                    "roles": [Role.MEMBER],
                },
                created_by=admin,
            )
        assert "members page" in exc.value.message.lower()

    def test_creates_pending_invitation_user(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        with patch("apps.shared.invitations._send_invitation_email"):
            payload = create_user_with_invite(
                data={
                    "first_name": "X",
                    "last_name": "Y",
                    "email": "newstaff@example.com",
                    "roles": [Role.STAFF],
                },
                created_by=admin,
            )
        assert payload["account_status"] == "pending_invitation"
        assert payload["is_active"] is False
        assert Role.STAFF in payload["roles"]


class TestAdminUserUpdate:
    def test_can_deactivate_active_user(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        target = JasminUserFactory(account_status="active", roles=[Role.STAFF])
        payload = update_user_admin(
            user=target, data={"account_status": "inactive"}, actor=admin
        )
        assert payload["account_status"] == "inactive"
        assert payload["is_active"] is False

    def test_can_reactivate_inactive_user(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        target = JasminUserFactory(account_status="inactive", roles=[Role.STAFF])
        payload = update_user_admin(
            user=target, data={"account_status": "active"}, actor=admin
        )
        assert payload["account_status"] == "active"
        assert payload["is_active"] is True

    def test_cannot_skip_pending_invitation_via_status(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        target = JasminUserFactory(account_status="pending_invitation")
        with pytest.raises(AdminUserError):
            update_user_admin(
                user=target, data={"account_status": "active"}, actor=admin
            )

    def test_cannot_skip_pending_approval_via_status(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        target = JasminUserFactory(account_status="pending_approval")
        with pytest.raises(AdminUserError):
            update_user_admin(
                user=target, data={"account_status": "active"}, actor=admin
            )

    def test_status_must_be_in_whitelist(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        target = JasminUserFactory(account_status="active")
        with pytest.raises(AdminUserError):
            update_user_admin(
                user=target,
                data={"account_status": "pending_approval"},
                actor=admin,
            )

    def test_cannot_grant_member_role_without_member_row(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        target = JasminUserFactory(roles=[Role.STAFF])
        with pytest.raises(AdminUserError) as exc:
            update_user_admin(
                user=target,
                data={"roles": [Role.STAFF, Role.MEMBER]},
                actor=admin,
            )
        assert "not linked to a member record" in exc.value.message.lower()

    def test_cannot_remove_member_role_while_member_exists(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        target = JasminUserFactory(roles=[Role.STAFF])
        MemberFactory(user=target)
        target.refresh_from_db()
        assert Role.MEMBER in target.roles
        with pytest.raises(AdminUserError) as exc:
            update_user_admin(user=target, data={"roles": [Role.STAFF]}, actor=admin)
        assert "delete the member first" in exc.value.message.lower()


# --------------------------------------------------------------------------- #
# Member.email is shareable; the LOGIN is not                                  #
# --------------------------------------------------------------------------- #


class TestMemberEmailSharing:
    """``Member.email`` is deliberately NOT unique.

    Two members legitimately share one inbox — an elderly couple with a single
    address is the ordinary case, and refusing it drops a real Mitglied from the
    Mitgliederliste. Each still has their own member_number, subscription and
    equity, and both receive their documents at the shared address.

    What is NOT shareable is a LOGIN: ``JasminUser.email`` is the
    ``USERNAME_FIELD`` and stays unique, so at most one of them holds the user
    account and the other is office-managed. That boundary is what the last two
    tests pin down — it is the reason relaxing ``Member.email`` is safe.
    """

    def test_two_members_may_share_an_email(self, tenant):
        MemberFactory(email="dup@example.com")
        MemberFactory(email="dup@example.com")
        assert Member.objects.filter(email="dup@example.com").count() == 2

    def test_multiple_null_emails_allowed(self, tenant):
        MemberFactory(email=None)
        MemberFactory(email=None)
        assert Member.objects.filter(email__isnull=True).count() == 2

    def test_the_login_is_still_exclusive(self, tenant):
        """``JasminUser.email`` keeps its unique constraint — the relaxation
        must not have leaked across to the auth identity."""
        JasminUserFactory(email="dup@example.com")
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                JasminUserFactory(email="dup@example.com")

    def test_one_user_cannot_be_linked_to_two_members(self, tenant):
        """``Member.user`` is a OneToOne, so the second member on a shared
        inbox cannot claim the same account even by direct assignment."""
        user = JasminUserFactory(email="dup@example.com")
        MemberFactory(email="dup@example.com", user=user)
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                MemberFactory(email="dup@example.com", user=user)


# --------------------------------------------------------------------------- #
# MemberViewSet.create — enrol-existing-user flow                              #
# --------------------------------------------------------------------------- #


@pytest.fixture
def office_client(tenant):
    user = JasminUserFactory(roles=[Role.OFFICE])
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


class TestMemberViewSetCreateEnrol:
    URL = "/api/commissioning/members/"

    def _payload(self, **overrides):
        base = {
            "first_name": "New",
            "last_name": "Member",
            "email": "fresh@example.com",
            "is_active": True,
            "is_trial": False,
            "number_of_rates": 0,
            "is_student": False,
        }
        base.update(overrides)
        return base

    def test_links_existing_active_user_and_confirms(self, office_client, tenant):
        client, _ = office_client
        existing = JasminUserFactory(email="alice@example.com", account_status="active")
        resp = client.post(
            self.URL,
            data=self._payload(email="alice@example.com", notify_user=False),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        member = Member.objects.get(email="alice@example.com")
        assert member.user_id == existing.id
        assert member.admin_confirmed is True
        existing.refresh_from_db()
        assert Role.MEMBER in existing.roles
        assert existing.account_status == "active"

    def test_rejects_pending_approval_user(self, office_client, tenant):
        client, _ = office_client
        JasminUserFactory(
            email="pending@example.com", account_status="pending_approval"
        )
        resp = client.post(
            self.URL,
            data=self._payload(email="pending@example.com"),
            format="json",
        )
        assert resp.status_code == status.HTTP_409_CONFLICT
        assert not Member.objects.filter(email="pending@example.com").exists()

    def test_rejects_inactive_user(self, office_client, tenant):
        client, _ = office_client
        JasminUserFactory(email="inactive@example.com", account_status="inactive")
        resp = client.post(
            self.URL,
            data=self._payload(email="inactive@example.com"),
            format="json",
        )
        assert resp.status_code == status.HTTP_409_CONFLICT

    def test_links_pending_invitation_user_without_confirm(self, office_client, tenant):
        client, _ = office_client
        invited = JasminUserFactory(
            email="invited@example.com",
            account_status="pending_invitation",
        )
        resp = client.post(
            self.URL,
            data=self._payload(email="invited@example.com"),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        member = Member.objects.get(email="invited@example.com")
        assert member.user_id == invited.id
        assert member.admin_confirmed is False  # waits for accept

    def test_office_cannot_link_a_staff_login(self, office_client, tenant):
        client, _ = office_client
        staff = JasminUserFactory(email="staff@example.com", roles=[Role.ADMIN])

        resp = client.post(
            self.URL, data=self._payload(email="staff@example.com"), format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "member.linking_staff_login_needs_admin"
        assert not Member.objects.filter(email="staff@example.com").exists()
        staff.refresh_from_db()
        assert staff.roles == [Role.ADMIN]

    def test_an_admin_links_a_staff_login_after_step_up(self, tenant):
        admin = JasminUserFactory(roles=[Role.ADMIN])
        staff = JasminUserFactory(email="staff@example.com", roles=[Role.OFFICE])
        payload = self._payload(email="staff@example.com", notify_user=False)

        without_step_up = APIClient()
        without_step_up.force_authenticate(user=admin)
        resp = without_step_up.post(self.URL, data=payload, format="json")
        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "auth.step_up_required"
        assert not Member.objects.filter(email="staff@example.com").exists()

        with_step_up = APIClient()
        with_step_up.force_authenticate(user=admin, token=make_step_up_token(admin))
        resp = with_step_up.post(self.URL, data=payload, format="json")
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert Member.objects.get(email="staff@example.com").user_id == staff.id

    def test_an_address_of_another_members_login_creates_an_unlinked_member(
        self, office_client, tenant
    ):
        client, _ = office_client
        login = JasminUserFactory(email="dup@example.com", account_status="active")
        holder = MemberFactory(user=login, email="dup@example.com")

        resp = client.post(
            self.URL,
            data=self._payload(email="dup@example.com"),
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert resp.data["email_has_login_of_other_member"] is True
        assert resp.data["linked_user_info"] is None
        added = Member.objects.exclude(pk=holder.pk).get(email="dup@example.com")
        assert added.user_id is None
        assert added.admin_confirmed is False
        holder.refresh_from_db()
        assert holder.user_id == login.pk
        login.refresh_from_db()
        assert login.roles == [Role.MEMBER]
        assert login.account_status == "active"

    def test_a_staff_login_of_another_member_needs_no_admin(
        self, office_client, tenant
    ):
        """Nothing is linked, so there is nothing for an admin to decide."""
        client, _ = office_client
        staff = JasminUserFactory(email="staff@example.com", roles=[Role.OFFICE])
        holder = MemberFactory(user=staff, email="staff@example.com")

        resp = client.post(
            self.URL, data=self._payload(email="staff@example.com"), format="json"
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert resp.data["email_has_login_of_other_member"] is True
        added = Member.objects.exclude(pk=holder.pk).get(email="staff@example.com")
        assert added.user_id is None

    def test_an_inactive_login_of_another_member_is_refused(
        self, office_client, tenant
    ):
        client, _ = office_client
        login = JasminUserFactory(email="left@example.com", account_status="inactive")
        MemberFactory(user=login, email="left@example.com")

        resp = client.post(
            self.URL, data=self._payload(email="left@example.com"), format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "member.user_in_blocked_status"
        assert Member.objects.filter(email="left@example.com").count() == 1

    @pytest.mark.parametrize("has_login", [True, False])
    def test_the_answer_flags_no_other_member_otherwise(
        self, office_client, tenant, has_login
    ):
        client, _ = office_client
        if has_login:
            JasminUserFactory(email="own@example.com", account_status="active")

        resp = client.post(
            self.URL, data=self._payload(email="own@example.com"), format="json"
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert resp.data["email_has_login_of_other_member"] is False
        member = Member.objects.get(email="own@example.com")
        assert (member.user_id is not None) is has_login


@pytest.mark.django_db
class TestMemberUserLinkRoleSync:
    """``Member.save`` keeps ``Role.MEMBER`` in sync BIDIRECTIONALLY: linking
    grants the role, and unlinking or relinking the member's user strips it from
    the user it no longer points at (else an offboarded/relinked user keeps
    member access).
    """

    def test_linking_grants_member_role(self, tenant):
        user = JasminUserFactory(roles=[])
        MemberFactory(user=user)
        user.refresh_from_db()
        assert Role.MEMBER in user.roles

    def test_unlinking_user_retracts_member_role(self, tenant):
        user = JasminUserFactory(roles=[])
        member = MemberFactory(user=user)
        user.refresh_from_db()
        assert Role.MEMBER in user.roles

        member.user = None
        member.save()

        user.refresh_from_db()
        assert Role.MEMBER not in user.roles

    def test_relinking_to_new_user_moves_member_role(self, tenant):
        user_a = JasminUserFactory(roles=[])
        user_b = JasminUserFactory(roles=[])
        member = MemberFactory(user=user_a)
        user_a.refresh_from_db()
        assert Role.MEMBER in user_a.roles

        member.user = user_b
        member.save()

        user_a.refresh_from_db()
        user_b.refresh_from_db()
        assert Role.MEMBER not in user_a.roles  # old user loses it
        assert Role.MEMBER in user_b.roles  # new user gains it


# --------------------------------------------------------------------------- #
# Pytest tweak: provide a request factory fixture name `rf`                    #
# --------------------------------------------------------------------------- #


@pytest.fixture
def rf():
    from rest_framework.test import APIRequestFactory

    return APIRequestFactory()
