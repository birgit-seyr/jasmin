"""Tests for the Art-17 deletion PREVIEW (dry-run).

Covers persona detection (Member / Customer / Staff), the ``preview_deletion``
payload shape + fidelity to ``FIELD_CLASSIFICATION`` and the retention check,
the preview of a member or reseller without a login, the "writes nothing"
guarantee, and the office's two endpoints — by user and by pending request.
"""

from __future__ import annotations

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.commissioning.models import (
    CoopShare,
    CoopShareTransfer,
    Member,
    MemberLoan,
    ShareDelivery,
    Subscription,
)
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    JasminUserFactory,
    MemberFactory,
    ResellerFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SubscriptionFactory,
)
from apps.gdpr.field_classes import FIELD_CLASSIFICATION
from apps.gdpr.models import DeletionRequestState
from apps.gdpr.services import GDPRService, Persona
from apps.gdpr.services.subject_emails import subject_email_keys
from apps.gdpr.services.subjects import ErasureSubject


def _models_by_label(preview: dict) -> dict[str, dict]:
    return {m["model"]: m for m in preview["models"]}


def _member_row(model: type, member: Member):
    """One row of ``model`` that belongs to ``member``."""
    if model is CoopShare:
        return CoopShareFactory(member=member)
    if model is MemberLoan:
        return MemberLoan.objects.create(
            member=member,
            amount=100,
            interest_rate=0,
            start_date=datetime.date(2026, 1, 5),
        )
    subscription = SubscriptionFactory(member=member)
    if model is Subscription:
        return subscription
    station_day = subscription.default_delivery_station_day
    return ShareDeliveryFactory(
        subscription=subscription,
        share=ShareFactory(
            delivery_day=station_day.delivery_day,
            share_type_variation=subscription.share_type_variation,
        ),
        delivery_station_day=station_day,
    )


@pytest.mark.django_db
class TestDetectPersona:
    def test_member_is_member_persona(self, tenant):
        user = JasminUserFactory(roles=["member"])
        MemberFactory(user=user)
        subject = ErasureSubject.of_user(user)
        assert GDPRService.detect_subject_persona(subject) is Persona.MEMBER

    def test_reseller_only_is_customer_persona(self, tenant):
        user = JasminUserFactory(roles=["member"])
        ResellerFactory(linked_user=user)
        subject = ErasureSubject.of_user(user)
        assert GDPRService.detect_subject_persona(subject) is Persona.CUSTOMER

    def test_no_member_no_reseller_is_staff_persona(self, tenant):
        user = JasminUserFactory(roles=["office"])
        subject = ErasureSubject.of_user(user)
        assert GDPRService.detect_subject_persona(subject) is Persona.STAFF

    def test_member_who_is_also_reseller_is_member_persona(self, tenant):
        # The stricter registry obligation governs — MEMBER wins the label.
        user = JasminUserFactory(roles=["member"])
        MemberFactory(user=user)
        ResellerFactory(linked_user=user)
        subject = ErasureSubject.of_user(user)
        assert GDPRService.detect_subject_persona(subject) is Persona.MEMBER


@pytest.mark.django_db
class TestPreviewDeletionShape:
    def test_staff_preview_lists_jasmin_user_fields_and_can_delete(self, tenant):
        user = JasminUserFactory(roles=["office"], email="clerk@example.com")

        preview = GDPRService.preview_deletion(user)

        assert preview["persona"] == "staff"
        assert preview["has_member"] is False
        assert preview["has_reseller"] is False
        assert preview["can_anonymize_now"] is True
        assert preview["retention_blocks"] == []
        assert preview["retention_block_codes"] == []

        models = _models_by_label(preview)
        assert "accounts.JasminUser" in models
        scrubbed = {
            f["field"] for f in models["accounts.JasminUser"]["scrubbed_fields"]
        }
        assert {"email", "first_name", "last_name"} <= scrubbed
        assert preview["field_count"] >= len(scrubbed)
        assert preview["model_count"] == len(preview["models"])

    def test_member_preview_includes_member_model(self, tenant):
        user = JasminUserFactory(roles=["member"])
        MemberFactory(user=user)

        preview = GDPRService.preview_deletion(user)

        assert preview["persona"] == "member"
        assert preview["has_member"] is True
        models = _models_by_label(preview)
        assert "commissioning.Member" in models
        # The Member scrub list carries a known TOMBSTONE + a PII_IMMEDIATE.
        member_fields = {
            f["field"]: f["action"]
            for f in models["commissioning.Member"]["scrubbed_fields"]
        }
        assert member_fields.get("first_name") == "tombstone"
        assert member_fields.get("email") == "pii_immediate"

    def test_member_preview_counts_transfer_notes_on_both_sides(self, tenant):
        user = JasminUserFactory(roles=["member"])
        member = MemberFactory(user=user)
        other = MemberFactory()
        transfer = CoopShareTransfer.objects.create(
            from_member=member,
            to_member=other,
            amount_of_coop_shares=1,
            transfer_date=datetime.date(2026, 3, 2),
            note="sold",
        )
        CoopShareFactory(
            member=member, amount_of_coop_shares=-1, transfer=transfer, note="to other"
        )
        CoopShareFactory(
            member=other, amount_of_coop_shares=1, transfer=transfer, note="from member"
        )

        entry = _models_by_label(GDPRService.preview_deletion(user))[
            "commissioning.CoopShareTransfer"
        ]

        assert entry["row_count"] == 3
        assert [field["field"] for field in entry["scrubbed_fields"]] == ["note"]

    def test_member_preview_counts_the_share_requests_it_deletes(self, tenant):
        user = JasminUserFactory(roles=["member"])
        CoopShareFactory(
            member=MemberFactory(user=user),
            admin_confirmed=False,
            admin_rejected_at=timezone.now(),
        )

        entry = _models_by_label(GDPRService.preview_deletion(user))[
            "commissioning.CoopShare"
        ]

        assert entry["row_count"] == 1

    @pytest.mark.parametrize("text, counted", [("ill", 1), ("", 0), (None, 0)])
    @pytest.mark.parametrize(
        "model, field",
        [
            (Subscription, "cancellation_reason"),
            (Subscription, "admin_rejection_reason"),
            (CoopShare, "cancellation_reason"),
            (CoopShare, "admin_rejection_reason"),
            (CoopShare, "note"),
            (MemberLoan, "cancelled_reason"),
            (MemberLoan, "admin_rejection_reason"),
            (ShareDelivery, "note"),
        ],
    )
    @pytest.mark.usefixtures("tenant")
    def test_member_preview_counts_rows_with_any_text_to_clear(
        self, model, field, text, counted
    ):
        user = JasminUserFactory(roles=["member"])
        row = _member_row(model, MemberFactory(user=user))
        model.objects.filter(pk=row.pk).update(**{field: text})

        models = _models_by_label(GDPRService.preview_deletion(user))

        label = model._meta.label
        assert (models[label]["row_count"] if label in models else 0) == counted

    def test_member_preview_leaves_out_empty_transfer_notes(self, tenant):
        user = JasminUserFactory(roles=["member"])
        CoopShareTransfer.objects.create(
            from_member=MemberFactory(user=user),
            to_member=MemberFactory(),
            amount_of_coop_shares=1,
            transfer_date=datetime.date(2026, 3, 2),
            note="",
        )

        models = _models_by_label(GDPRService.preview_deletion(user))

        assert "commissioning.CoopShareTransfer" not in models

    def test_every_classified_model_is_looked_at(self, tenant):
        """A model whose fields the erasure clears must not be missing from the
        preview."""
        user = JasminUserFactory(roles=["member"])
        MemberFactory(user=user)
        ResellerFactory(linked_user=user)
        subject = ErasureSubject.of_user(user)

        presence = GDPRService._preview_presence(subject, subject_email_keys(subject))

        assert set(presence) == set(FIELD_CLASSIFICATION)

    def test_customer_preview_includes_reseller_model(self, tenant):
        user = JasminUserFactory(roles=["member"])
        ResellerFactory(linked_user=user)

        preview = GDPRService.preview_deletion(user)

        assert preview["persona"] == "customer"
        assert preview["has_reseller"] is True
        assert "commissioning.Reseller" in _models_by_label(preview)
        targets = {channel["target"] for channel in preview["side_channels"]}
        assert {"reseller_documents", "organic_certificates"} <= targets

    @pytest.mark.parametrize("target", ["sepa_export", "reseller_documents"])
    def test_accounting_files_are_left_to_the_nightly_sweep(self, tenant, target):
        user = JasminUserFactory(roles=["member"])
        MemberFactory(user=user)
        ResellerFactory(linked_user=user)

        preview = GDPRService.preview_deletion(user)

        [channel] = [c for c in preview["side_channels"] if c["target"] == target]
        assert "by the nightly sweep once their retention" in channel["description"]

    def test_side_channels_present(self, tenant):
        user = JasminUserFactory(roles=["office"])
        preview = GDPRService.preview_deletion(user)
        targets = {c["target"] for c in preview["side_channels"]}
        # auditlog + axes always; sepa/reseller only when the persona applies.
        assert {"auditlog", "axes"} <= targets
        assert "sepa_export" not in targets  # no member


@pytest.mark.django_db
class TestPreviewRetentionSurfacing:
    def test_open_coop_share_blocks_and_is_surfaced(self, tenant):
        user = JasminUserFactory(roles=["member"])
        member = MemberFactory(user=user)
        CoopShareFactory(member=member)  # open share → retention block

        preview = GDPRService.preview_deletion(user)

        assert preview["can_anonymize_now"] is False
        assert preview["retention_blocks"], "expected a CoopShare retention block"
        assert any("CoopShare" in reason for reason in preview["retention_blocks"])
        assert preview["retention_block_codes"] == [
            {"code": "open_coop_shares", "count": 1}
        ]


@pytest.mark.django_db
class TestPreviewWritesNothing:
    def test_preview_does_not_mutate_the_user_or_member(self, tenant):
        user = JasminUserFactory(roles=["member"], email="real@example.com")
        member = MemberFactory(user=user, first_name="Realname")

        GDPRService.preview_deletion(user)

        user.refresh_from_db()
        member.refresh_from_db()
        assert user.email == "real@example.com"
        assert member.first_name == "Realname"


@pytest.mark.django_db
class TestPreviewEndpoint:
    def _url(self, user_id: str) -> str:
        return reverse("gdpr-admin-preview-deletion", kwargs={"user_id": user_id})

    def test_admin_gets_preview(self, tenant):
        admin = JasminUserFactory(roles=["admin"])
        target = JasminUserFactory(roles=["member"])
        MemberFactory(user=target)

        client = APIClient()
        client.force_authenticate(user=admin)
        resp = client.get(self._url(str(target.id)))

        assert resp.status_code == 200
        assert resp.data["persona"] == "member"
        assert resp.data["user_id"] == str(target.id)
        assert "commissioning.Member" in {m["model"] for m in resp.data["models"]}
        assert "can_anonymize_now" in resp.data

    def test_carries_the_blockers_as_sentences_and_coded(self, tenant):
        admin = JasminUserFactory(roles=["admin"])
        target = JasminUserFactory(roles=["member"])
        CoopShareFactory(member=MemberFactory(user=target))

        client = APIClient()
        client.force_authenticate(user=admin)
        body = client.get(self._url(str(target.id))).json()

        assert body["retention_blocks"] == [
            "1 open CoopShare(s) (GenG §5: cancel before anonymisation)"
        ]
        assert body["retention_block_codes"] == [
            {"code": "open_coop_shares", "count": 1}
        ]

    @pytest.mark.parametrize(
        "role,status", [("office", 200), ("management", 200), ("member", 403)]
    )
    def test_is_open_to_the_office_and_the_management(self, tenant, role, status):
        target = JasminUserFactory(roles=["member"])

        client = APIClient()
        client.force_authenticate(user=JasminUserFactory(roles=[role]))
        resp = client.get(self._url(str(target.id)))

        assert resp.status_code == status

    def test_unknown_user_id_404(self, tenant):
        admin = JasminUserFactory(roles=["admin"])
        client = APIClient()
        client.force_authenticate(user=admin)
        resp = client.get(self._url("does-not-exist"))
        assert resp.status_code == 404


@pytest.mark.django_db
class TestPreviewWithoutLogin:
    def test_member_without_login(self, tenant):
        member = MemberFactory(user=None, email="paper@example.com")

        preview = GDPRService.preview_subject_deletion(ErasureSubject.of_member(member))

        assert preview["persona"] == "member"
        assert preview["user_id"] == ""
        assert preview["user_email"] == "paper@example.com"
        models = _models_by_label(preview)
        assert "commissioning.Member" in models
        # No login, so no account and no invitations to scrub.
        assert "accounts.JasminUser" not in models
        assert "commissioning.UserInvitation" not in models

    def test_reseller_without_login(self, tenant):
        reseller = ResellerFactory(linked_user=None)

        preview = GDPRService.preview_subject_deletion(
            ErasureSubject.of_reseller(reseller)
        )

        assert preview["persona"] == "customer"
        assert preview["has_reseller"] is True
        assert "commissioning.Reseller" in _models_by_label(preview)
        assert "accounts.JasminUser" not in _models_by_label(preview)


@pytest.mark.django_db
class TestPendingRequestPreviewEndpoint:
    def _url(self, request_id: str) -> str:
        return reverse(
            "gdpr-admin-preview-pending-deletion", kwargs={"request_id": request_id}
        )

    def _admin_client(self) -> tuple[APIClient, object]:
        admin = JasminUserFactory(roles=["admin"])
        client = APIClient()
        client.force_authenticate(user=admin)
        return client, admin

    def test_previews_a_request_filed_for_a_member_without_login(self, tenant):
        client, admin = self._admin_client()
        member = MemberFactory(user=None)
        deletion_request = GDPRService.file_deletion_for_subject(
            ErasureSubject.of_member(member), admin_user=admin, channel="letter"
        )

        resp = client.get(self._url(str(deletion_request.pk)))

        assert resp.status_code == 200
        assert resp.data["persona"] == "member"
        assert resp.data["user_id"] == ""
        assert "commissioning.Member" in {m["model"] for m in resp.data["models"]}

    def test_previews_a_self_service_request(self, tenant):
        client, _admin = self._admin_client()
        user = JasminUserFactory(roles=["member"])
        MemberFactory(user=user)
        deletion_request = GDPRService.request_deletion(user)
        deletion_request.state = DeletionRequestState.PENDING_ADMIN
        deletion_request.save(update_fields=["state"])

        resp = client.get(self._url(str(deletion_request.pk)))

        assert resp.status_code == 200
        assert resp.data["user_id"] == str(user.pk)

    def test_request_not_waiting_for_approval_is_409(self, tenant):
        client, _admin = self._admin_client()
        user = JasminUserFactory(roles=["member"])
        deletion_request = GDPRService.request_deletion(user)  # PENDING_EMAIL

        resp = client.get(self._url(str(deletion_request.pk)))

        assert resp.status_code == 409
        assert resp.data["code"] == "gdpr.deletion_not_pending_admin"

    @pytest.mark.parametrize(
        "role,status", [("office", 200), ("management", 200), ("staff", 403)]
    )
    def test_is_open_to_the_office_and_the_management(self, tenant, role, status):
        _client, admin = self._admin_client()
        member = MemberFactory(user=None)
        deletion_request = GDPRService.file_deletion_for_subject(
            ErasureSubject.of_member(member), admin_user=admin, channel="phone"
        )
        client = APIClient()
        client.force_authenticate(user=JasminUserFactory(roles=[role]))

        resp = client.get(self._url(str(deletion_request.pk)))

        assert resp.status_code == status

    def test_unknown_request_404(self, tenant):
        client, _admin = self._admin_client()
        resp = client.get(self._url("does-not-exist"))
        assert resp.status_code == 404
