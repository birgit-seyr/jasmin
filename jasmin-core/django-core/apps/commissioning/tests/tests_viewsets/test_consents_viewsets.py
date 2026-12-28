"""HTTP-layer tests for the consent viewsets.

These tests prove the access matrix that an auditor will actually
care about: who can see what, who can write what, who can be
spoofed. The model + service tests in tests_models / tests_services
cover the data invariants — these cover the policy.

Access matrix locked in below:

  ConsentDocument
    list / retrieve / current   anonymous + member + office  →  200
    create / update / destroy   anonymous + member           →  403
                                office                        →  201/200/204

  ConsentRecord
    list                        anonymous                    →  401/403
                                member                       →  200 (own only)
                                office                       →  200 (all + ?member=)
    create                      anonymous                    →  401/403
                                member (no payload member)   →  201, pinned to self
                                member (payload says other)  →  403
                                office (payload says X)      →  201 for X
    revoke                      anonymous                    →  401/403
                                non-owning member            →  404 (scoped out)
                                owning member                →  200
                                office                       →  200
                                a contract's signature       →  409
    update / destroy            everyone                     →  405
"""

from __future__ import annotations

import datetime
from unittest.mock import patch

import pytest
import time_machine
from django.core.files.base import ContentFile
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.commissioning.models import (
    ConsentDocument,
    ConsentKind,
    ConsentRecord,
    Member,
)
from apps.commissioning.tests.factories import MemberFactory

# --------------------------------------------------------------------------- #
# Helpers                                                                     #
# --------------------------------------------------------------------------- #


def _make_doc(
    *,
    kind: str = ConsentKind.PRIVACY,
    locale: str = "de",
    version: str = "v1",
    valid_from: datetime.date | None = None,
    body: str = "We process your data lawfully.",
) -> ConsentDocument:
    return ConsentDocument.objects.create(
        kind=kind,
        locale=locale,
        version=version,
        valid_from=valid_from or datetime.date(2026, 1, 1),
        body=body,
    )


def _authed_client(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def member_client(tenant, member_user):
    """APIClient authed as a member-role JasminUser that ALSO has a
    Member profile attached (needed for ``own_member_id`` lookups
    inside consent endpoints)."""
    member = MemberFactory(user=member_user)
    client = _authed_client(member_user)
    # Stash for convenience — tests need both the client and the
    # member to assert "scoped to own".
    client._test_member = member  # type: ignore[attr-defined]
    return client


# --------------------------------------------------------------------------- #
# ConsentDocument — read access (public)                                      #
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
class TestConsentDocumentReadAccess:
    """The registration wizard fetches documents anonymously; staff
    also need to list them. None of the read endpoints touch member
    PII, so they're ``AllowAny`` via ``public_read_actions``."""

    URL_LIST = reverse("consent_document-list")

    def test_anonymous_can_list(self, anon_client, tenant):
        _make_doc()
        resp = anon_client.get(self.URL_LIST)
        assert resp.status_code == status.HTTP_200_OK

    def test_anonymous_can_retrieve(self, anon_client, tenant):
        doc = _make_doc()
        resp = anon_client.get(reverse("consent_document-detail", args=[doc.pk]))
        assert resp.status_code == status.HTTP_200_OK

    def test_a_version_not_in_force_yet_is_the_offices_alone(
        self, anon_client, member_client, api_client, tenant
    ):
        in_force = _make_doc()
        draft = _make_doc(version="v2", valid_from=datetime.date(2026, 7, 1))
        detail = reverse("consent_document-detail", args=[draft.pk])
        pdf = reverse("consent_document-download-pdf", args=[draft.pk])

        for client in (anon_client, member_client):
            listed = client.get(self.URL_LIST)
            assert [row["id"] for row in listed.data] == [in_force.pk]
            assert client.get(detail).status_code == status.HTTP_404_NOT_FOUND
            assert client.get(pdf).status_code == status.HTTP_404_NOT_FOUND

        listed = api_client.get(self.URL_LIST)
        assert {row["id"] for row in listed.data} == {in_force.pk, draft.pk}
        assert api_client.get(detail).status_code == status.HTTP_200_OK

    def test_anonymous_can_call_current(self, anon_client, tenant):
        doc = _make_doc()
        resp = anon_client.get(
            reverse("consent_document-current"),
            {"kind": "privacy", "locale": "de"},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["id"] == doc.pk

    def test_current_returns_404_when_no_document_exists(self, anon_client, tenant):
        resp = anon_client.get(
            reverse("consent_document-current"),
            {"kind": "privacy", "locale": "de"},
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_office_can_list(self, api_client, tenant):
        _make_doc()
        resp = api_client.get(self.URL_LIST)
        assert resp.status_code == status.HTTP_200_OK

    def test_member_can_list(self, member_client, tenant):
        _make_doc()
        resp = member_client.get(self.URL_LIST)
        assert resp.status_code == status.HTTP_200_OK

    def test_list_filters_by_kind(self, anon_client, tenant):
        _make_doc(kind=ConsentKind.PRIVACY)
        _make_doc(kind=ConsentKind.SEPA)

        resp = anon_client.get(self.URL_LIST, {"kind": ConsentKind.SEPA})

        assert resp.status_code == status.HTTP_200_OK
        assert [doc["kind"] for doc in resp.data] == [ConsentKind.SEPA]

    def test_list_without_a_locale_returns_every_locale(self, anon_client, tenant):
        """Listing filters by locale only when one is asked for, so every
        translation of a kind is visible at once. A default locale on the
        shared catalogue entry would hide all but the German rows."""
        german = _make_doc(locale="de")
        english = _make_doc(locale="en")

        resp = anon_client.get(self.URL_LIST, {"kind": ConsentKind.PRIVACY})

        assert resp.status_code == status.HTTP_200_OK
        assert {doc["id"] for doc in resp.data} == {german.pk, english.pk}

    def test_list_with_an_unknown_kind_is_refused(self, anon_client, tenant):
        resp = anon_client.get(self.URL_LIST, {"kind": "privicy"})

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "query.invalid_param"
        assert resp.data["field"] == "kind"

    def test_current_with_an_unknown_kind_is_refused(self, anon_client, tenant):
        """``current`` reports a bad ``kind`` with the same error envelope as
        the list action beside it, so a client branches on one code."""
        resp = anon_client.get(reverse("consent_document-current"), {"kind": "privicy"})

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "query.invalid_param"
        assert resp.data["field"] == "kind"

    def test_current_without_a_kind_is_refused(self, anon_client, tenant):
        resp = anon_client.get(reverse("consent_document-current"))

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "query.invalid_param"
        assert resp.data["field"] == "kind"

    def test_current_without_a_locale_looks_up_the_primary_locale(
        self, anon_client, tenant
    ):
        """An absent ``locale`` narrows to ``de`` rather than matching any
        locale — two locales of one kind are both in force, and answering
        with whichever sorts first would hand the caller a document in a
        language they did not ask for."""
        english = _make_doc(locale="en")

        resp = anon_client.get(
            reverse("consent_document-current"), {"kind": ConsentKind.PRIVACY}
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

        german = _make_doc(locale="de")
        resp = anon_client.get(
            reverse("consent_document-current"), {"kind": ConsentKind.PRIVACY}
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["id"] == german.pk
        assert resp.data["id"] != english.pk

    def test_current_trims_a_padded_locale(self, anon_client, tenant):
        """A catalogued string is matched byte for byte, so the action
        normalises the locale before the lookup: a padded value resolves to
        the document for that locale rather than to none at all."""
        german = _make_doc(locale="de")

        resp = anon_client.get(
            reverse("consent_document-current"),
            {"kind": ConsentKind.PRIVACY, "locale": "  de  "},
        )

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["id"] == german.pk


# --------------------------------------------------------------------------- #
# ConsentDocument — write access (office only)                                #
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
class TestConsentDocumentWriteAccess:
    URL_LIST = reverse("consent_document-list")

    BASE_PAYLOAD = {
        "kind": "privacy",
        "locale": "de",
        "version": "v2",
        "valid_from": "2026-06-01",
        "body": "Updated text",
    }

    def test_anonymous_cannot_create(self, anon_client, tenant):
        resp = anon_client.post(self.URL_LIST, self.BASE_PAYLOAD, format="json")
        assert resp.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_member_cannot_create(self, member_client, tenant):
        resp = member_client.post(self.URL_LIST, self.BASE_PAYLOAD, format="json")
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_office_can_create(self, api_client, tenant):
        resp = api_client.post(self.URL_LIST, self.BASE_PAYLOAD, format="json")
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["kind"] == "privacy"
        # body_sha256 + can_be_deleted come back in the response — that's
        # the DeletableMixin + auto-hash wiring working end-to-end.
        assert "body_sha256" in resp.data
        assert resp.data["can_be_deleted"] is True

    def test_member_cannot_delete(self, member_client, tenant):
        doc = _make_doc()
        resp = member_client.delete(reverse("consent_document-detail", args=[doc.pk]))
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_office_can_delete_unused_document(self, api_client, tenant):
        doc = _make_doc()
        resp = api_client.delete(reverse("consent_document-detail", args=[doc.pk]))
        assert resp.status_code == status.HTTP_204_NO_CONTENT

    def test_office_cannot_delete_referenced_document(self, api_client, tenant):
        """Append-only invariant at the HTTP layer: once a member has
        consented, the document is locked. Returns 409 via
        ``ConsentDocumentInUse`` (translated from ``ProtectedError``)."""
        doc = _make_doc()
        member = MemberFactory()
        ConsentRecord.objects.create(member=member, document=doc)

        resp = api_client.delete(reverse("consent_document-detail", args=[doc.pk]))
        assert resp.status_code == status.HTTP_409_CONFLICT


# --------------------------------------------------------------------------- #
# ConsentRecord — create                                                      #
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
class TestConsentRecordCreate:
    URL_LIST = reverse("consent_record-list")

    def test_anonymous_cannot_create(self, anon_client, tenant):
        doc = _make_doc()
        resp = anon_client.post(self.URL_LIST, {"document_id": doc.pk}, format="json")
        assert resp.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_member_create_pins_to_self_even_without_member_in_payload(
        self, member_client, tenant
    ):
        """A member-role caller POST'ing without a ``member`` field
        must get the consent attached to THEIR own Member id
        (via ``own_member_id`` server-side)."""
        doc = _make_doc()
        resp = member_client.post(self.URL_LIST, {"document_id": doc.pk}, format="json")
        assert resp.status_code == status.HTTP_201_CREATED
        own_member: Member = member_client._test_member  # type: ignore[attr-defined]
        assert resp.data["member"] == own_member.pk

    def test_member_cannot_record_consent_for_another_member(
        self, member_client, tenant
    ):
        """Spoofing check: a member POST'ing with someone else's
        ``member`` id must be rejected — otherwise any logged-in
        member could fabricate consents for any other member."""
        doc = _make_doc()
        someone_else = MemberFactory()
        resp = member_client.post(
            self.URL_LIST,
            {"document_id": doc.pk, "member": someone_else.pk},
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_member_sending_own_padded_id_is_recorded_not_refused(
        self, member_client, tenant
    ):
        """A member id arriving with surrounding whitespace is the caller's
        own id, so it must be recognised as such: the ownership comparison
        reads the same normalised value the lookup does."""
        doc = _make_doc()
        own_member: Member = member_client._test_member  # type: ignore[attr-defined]
        resp = member_client.post(
            self.URL_LIST,
            {"document_id": doc.pk, "member": f"  {own_member.pk}  "},
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["member"] == own_member.pk

    def test_member_padded_foreign_id_is_still_refused(self, member_client, tenant):
        """Normalising the id must not widen who a member may consent for:
        padding someone else's id is the same spoofing attempt."""
        doc = _make_doc()
        someone_else = MemberFactory()
        resp = member_client.post(
            self.URL_LIST,
            {"document_id": doc.pk, "member": f"  {someone_else.pk}  "},
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert not ConsentRecord.objects.filter(member=someone_else).exists()

    def test_office_can_record_on_behalf_of_a_member(self, api_client, tenant):
        doc = _make_doc()
        target = MemberFactory()
        resp = api_client.post(
            self.URL_LIST,
            {"document_id": doc.pk, "member": target.pk},
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["member"] == target.pk

    def test_office_padded_member_id_resolves_the_target_member(
        self, api_client, tenant
    ):
        doc = _make_doc()
        target = MemberFactory()
        resp = api_client.post(
            self.URL_LIST,
            {"document_id": doc.pk, "member": f" {target.pk} "},
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["member"] == target.pk

    def test_ip_address_is_captured_from_x_forwarded_for(self, member_client, tenant):
        """Cookies + nginx + gunicorn pipeline: the gateway appends the real
        client IP to ``X-Forwarded-For`` (``$proxy_add_x_forwarded_for``,
        TRUSTED_PROXY_COUNT=1), so the recorded consent IP must be the LAST
        entry — NOT the client-supplied, spoofable first one."""
        doc = _make_doc()
        resp = member_client.post(
            self.URL_LIST,
            {"document_id": doc.pk},
            format="json",
            HTTP_X_FORWARDED_FOR="203.0.113.7, 10.0.0.1",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        # 203.0.113.7 is the client-supplied (spoofable) entry; 10.0.0.1 is the
        # gateway-appended real client IP that must be the one recorded.
        assert resp.data["ip_address"] == "10.0.0.1"

    def test_user_agent_is_captured(self, member_client, tenant):
        doc = _make_doc()
        resp = member_client.post(
            self.URL_LIST,
            {"document_id": doc.pk},
            format="json",
            HTTP_USER_AGENT="Mozilla/5.0 RegistrationWizard/1.0",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert "RegistrationWizard" in resp.data["user_agent"]

    def test_a_consent_the_office_records_carries_no_address_or_browser(
        self, api_client, tenant
    ):
        """They would be the office's own, stored as the member's."""
        resp = api_client.post(
            self.URL_LIST,
            {"document_id": _make_doc().pk, "member": MemberFactory().pk},
            format="json",
            HTTP_X_FORWARDED_FOR="10.0.0.1",
            HTTP_USER_AGENT="Mozilla/5.0 Office/1.0",
        )

        assert resp.status_code == status.HTTP_201_CREATED
        record = ConsentRecord.objects.get(pk=resp.data["id"])
        assert record.ip_address is None
        assert record.user_agent == ""

    def test_unknown_document_returns_404(self, member_client, tenant):
        resp = member_client.post(
            self.URL_LIST,
            {"document_id": "does-not-exist"},
            format="json",
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @time_machine.travel(datetime.datetime(2026, 2, 2, 12, 0), tick=False)
    def test_a_document_not_in_force_is_refused(self, member_client, tenant):
        """Neither a superseded nor a future version was the text on show."""
        superseded = _make_doc(version="v1", valid_from=datetime.date(2025, 1, 1))
        ConsentDocument.objects.filter(pk=superseded.pk).update(
            valid_until=datetime.date(2025, 12, 31)
        )
        future = _make_doc(version="v3", valid_from=datetime.date(2026, 6, 1))

        for document in (superseded, future):
            resp = member_client.post(
                self.URL_LIST, {"document_id": document.pk}, format="json"
            )

            assert resp.status_code == status.HTTP_409_CONFLICT
            assert resp.data["code"] == "consent.document_not_in_force"
        assert not ConsentRecord.objects.filter(
            document__in=[superseded, future]
        ).exists()


# --------------------------------------------------------------------------- #
# ConsentRecord — list (scoping)                                              #
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
class TestConsentRecordListScoping:
    URL_LIST = reverse("consent_record-list")

    def test_anonymous_cannot_list(self, anon_client, tenant):
        resp = anon_client.get(self.URL_LIST)
        assert resp.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_member_sees_only_own_consents(self, member_client, tenant):
        own_member: Member = member_client._test_member  # type: ignore[attr-defined]
        other_member = MemberFactory()
        doc = _make_doc()
        ConsentRecord.objects.create(member=own_member, document=doc)
        ConsentRecord.objects.create(member=other_member, document=doc)

        resp = member_client.get(self.URL_LIST)
        assert resp.status_code == status.HTTP_200_OK
        member_ids = {row["member"] for row in resp.data}
        assert member_ids == {own_member.pk}

    def test_office_sees_all_consents(self, api_client, tenant):
        m1 = MemberFactory()
        m2 = MemberFactory()
        doc = _make_doc()
        ConsentRecord.objects.create(member=m1, document=doc)
        ConsentRecord.objects.create(member=m2, document=doc)

        resp = api_client.get(self.URL_LIST)
        assert resp.status_code == status.HTTP_200_OK
        member_ids = {row["member"] for row in resp.data}
        assert {m1.pk, m2.pk}.issubset(member_ids)

    def test_office_member_filter_narrows_to_that_member(self, api_client, tenant):
        m1 = MemberFactory()
        m2 = MemberFactory()
        doc = _make_doc()
        ConsentRecord.objects.create(member=m1, document=doc)
        ConsentRecord.objects.create(member=m2, document=doc)

        resp = api_client.get(self.URL_LIST, {"member": m1.pk})
        assert resp.status_code == status.HTTP_200_OK
        member_ids = {row["member"] for row in resp.data}
        assert member_ids == {m1.pk}


# --------------------------------------------------------------------------- #
# ConsentRecord — revoke                                                      #
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
class TestConsentRecordRevoke:
    @staticmethod
    def _revoke_url(record_id) -> str:
        return reverse("consent_record-revoke", args=[record_id])

    def test_anonymous_cannot_revoke(self, anon_client, tenant):
        member = MemberFactory()
        doc = _make_doc()
        record = ConsentRecord.objects.create(member=member, document=doc)

        resp = anon_client.post(self._revoke_url(record.pk), {}, format="json")
        assert resp.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_owning_member_can_revoke_own_consent(self, member_client, tenant):
        own_member: Member = member_client._test_member  # type: ignore[attr-defined]
        doc = _make_doc()
        record = ConsentRecord.objects.create(member=own_member, document=doc)

        resp = member_client.post(
            self._revoke_url(record.pk),
            {"reason": "I changed my mind"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        record.refresh_from_db()
        assert record.revoked_at is not None
        assert record.revoked_reason == "I changed my mind"

    def test_member_cannot_revoke_other_members_consent(self, member_client, tenant):
        """``scope_to_member`` filters the queryset before ``get_object``
        runs, so the foreign record is invisible — DRF returns 404,
        not 403 (don't leak existence)."""
        someone_else = MemberFactory()
        doc = _make_doc()
        record = ConsentRecord.objects.create(member=someone_else, document=doc)

        resp = member_client.post(self._revoke_url(record.pk), {}, format="json")
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_office_can_revoke_any_consent(self, api_client, tenant):
        member = MemberFactory()
        doc = _make_doc()
        record = ConsentRecord.objects.create(member=member, document=doc)

        resp = api_client.post(
            self._revoke_url(record.pk),
            {"reason": "Office revoked on member request"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        record.refresh_from_db()
        assert record.revoked_at is not None

    def test_double_revoke_returns_conflict(self, api_client, tenant):
        member = MemberFactory()
        doc = _make_doc()
        record = ConsentRecord.objects.create(member=member, document=doc)

        first = api_client.post(self._revoke_url(record.pk), {}, format="json")
        assert first.status_code == status.HTTP_200_OK

        second = api_client.post(self._revoke_url(record.pk), {}, format="json")
        assert second.status_code == status.HTTP_409_CONFLICT

    @pytest.mark.parametrize(
        "kind", [ConsentKind.COOP_CONTRACT, ConsentKind.SUBSCRIPTION_CONTRACT]
    )
    def test_a_contracts_signature_cannot_be_revoked(self, member_client, tenant, kind):
        own_member: Member = member_client._test_member  # type: ignore[attr-defined]
        record = ConsentRecord.objects.create(
            member=own_member, document=_make_doc(kind=kind)
        )

        resp = member_client.post(self._revoke_url(record.pk), {}, format="json")

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "consent.not_revocable"
        record.refresh_from_db()
        assert record.revoked_at is None

    @pytest.mark.parametrize(
        ("kind", "revocable"),
        [
            (ConsentKind.PRIVACY, True),
            (ConsentKind.SEPA, True),
            (ConsentKind.COOP_CONTRACT, False),
            (ConsentKind.SUBSCRIPTION_CONTRACT, False),
        ],
    )
    def test_each_record_says_whether_it_can_be_revoked(
        self, member_client, tenant, kind, revocable
    ):
        own_member: Member = member_client._test_member  # type: ignore[attr-defined]
        ConsentRecord.objects.create(member=own_member, document=_make_doc(kind=kind))

        resp = member_client.get(reverse("consent_record-list"))

        assert [row["can_be_revoked"] for row in resp.data] == [revocable]

    def test_a_revoked_record_can_no_longer_be_revoked(self, api_client, tenant):
        record = ConsentRecord.objects.create(
            member=MemberFactory(), document=_make_doc()
        )
        api_client.post(self._revoke_url(record.pk), {}, format="json")

        resp = api_client.get(reverse("consent_record-detail", args=[record.pk]))

        assert resp.data["can_be_revoked"] is False


@pytest.mark.django_db
class TestConsentRecordStaysAsRecorded:
    """Consent records are an append-only proof of consent: nobody edits or
    deletes one, the office included. A consent ends by ``revoke``."""

    @pytest.mark.parametrize("method", ["delete", "put", "patch"])
    def test_the_member_cannot_change_their_record(self, member_client, tenant, method):
        own_member: Member = member_client._test_member  # type: ignore[attr-defined]
        record = ConsentRecord.objects.create(member=own_member, document=_make_doc())

        resp = getattr(member_client, method)(
            reverse("consent_record-detail", args=[record.pk]), {}, format="json"
        )

        assert resp.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert ConsentRecord.objects.filter(pk=record.pk).exists()

    @pytest.mark.parametrize("method", ["delete", "put", "patch"])
    def test_the_office_cannot_change_a_record(self, api_client, tenant, method):
        record = ConsentRecord.objects.create(
            member=MemberFactory(), document=_make_doc()
        )

        resp = getattr(api_client, method)(
            reverse("consent_record-detail", args=[record.pk]), {}, format="json"
        )

        assert resp.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert ConsentRecord.objects.filter(pk=record.pk).exists()


# --------------------------------------------------------------------------- #
# ConsentDocument PDF download (WeasyPrint, generate-once + store)            #
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
class TestConsentDocumentPDFDownload:
    URL_NAME = "consent_document-download-pdf"

    @patch("apps.commissioning.services.consent_pdf.render_consent_pdf")
    def test_download_renders_stores_then_serves_cached(
        self, mock_render, api_client, tenant
    ):
        mock_render.return_value = ContentFile(b"%PDF-1.4 fake")
        doc = _make_doc()
        assert not doc.pdf
        url = reverse(self.URL_NAME, kwargs={"pk": doc.pk})

        resp = api_client.get(url)
        assert resp.status_code == status.HTTP_200_OK
        assert resp["Content-Type"] == "application/pdf"
        doc.refresh_from_db()
        assert doc.pdf  # stored on first access
        assert mock_render.call_count == 1

        # Second download serves the stored file — idempotent, no re-render.
        resp2 = api_client.get(url)
        assert resp2.status_code == status.HTTP_200_OK
        assert mock_render.call_count == 1

    @patch("apps.commissioning.services.consent_pdf.render_consent_pdf")
    def test_download_is_public(self, mock_render, anon_client, tenant):
        # The PDF is the same public policy text as retrieve (no member data).
        mock_render.return_value = ContentFile(b"%PDF-1.4 fake")
        doc = _make_doc()
        resp = anon_client.get(reverse(self.URL_NAME, kwargs={"pk": doc.pk}))
        assert resp.status_code == status.HTTP_200_OK

    def test_ensure_pdf_real_render(self, tenant):
        # Actually exercise WeasyPrint (skips cleanly where its native libs
        # aren't present, e.g. a minimal CI image).
        doc = _make_doc(body="<h1>Datenschutz</h1><p>ä ö ü ß</p>")
        try:
            doc.ensure_pdf()
        except OSError as exc:
            pytest.skip(f"WeasyPrint native libs unavailable: {exc}")
        doc.refresh_from_db()
        assert doc.pdf
        with doc.pdf.open("rb") as handle:
            assert handle.read(5).startswith(b"%PDF")

    def test_body_cannot_make_the_server_fetch_external_resources(
        self, tenant, monkeypatch
    ):
        """``body`` is office-authored HTML stored verbatim, so without a
        restrictive ``url_fetcher`` WeasyPrint resolves ``file://`` and
        internal HTTP references BY THE SERVER at render time — turning a
        tenant-office privilege into host file access / SSRF.

        Asserted at the socket, not at the output: a fetched secret rarely
        SHOWS UP in the PDF (a .txt won't decode as an image, CSS is parsed
        not echoed), so an output-only assertion passes even when the request
        is really being made. What matters is that no request is issued.
        """
        from urllib import request as urllib_request

        opened: list[str] = []
        real_open = urllib_request.OpenerDirector.open

        def spy(self, fullurl, *args, **kwargs):
            opened.append(str(getattr(fullurl, "full_url", fullurl)))
            return real_open(self, fullurl, *args, **kwargs)

        monkeypatch.setattr(urllib_request.OpenerDirector, "open", spy)

        doc = _make_doc(
            body=(
                "<p>ok</p>"
                '<img src="file:///etc/passwd">'
                '<link rel="stylesheet" href="http://127.0.0.1:9/x.css">'
            )
        )
        try:
            doc.ensure_pdf()
        except OSError as exc:
            pytest.skip(f"WeasyPrint native libs unavailable: {exc}")

        assert not opened, f"render issued outbound fetches: {opened}"

        # The render must still SUCCEED — a blocked reference degrades to a
        # missing asset, it must not break a legal artifact.
        doc.refresh_from_db()
        assert doc.pdf
        with doc.pdf.open("rb") as handle:
            assert handle.read(5).startswith(b"%PDF")

    def test_body_cannot_make_the_server_call_internal_hosts(self, tenant):
        """Same guard, SSRF side: no http(s) fetch may be issued from a body.

        Asserted at the fetcher rather than over the wire — the point is that
        the scheme is refused before any socket is opened.
        """
        from weasyprint.urls import URLFetcher, URLFetchingError

        from apps.commissioning.services.consent_pdf import (
            _ALLOWED_RESOURCE_PROTOCOLS,
        )

        fetcher = URLFetcher(allowed_protocols=_ALLOWED_RESOURCE_PROTOCOLS)
        for blocked in (
            "http://169.254.169.254/latest/meta-data/",
            "https://example.org/tracker.css",
            "file:///etc/passwd",
            "ftp://example.org/x",
        ):
            with pytest.raises((ValueError, URLFetchingError)):
                fetcher.fetch(blocked)

        # ``data:`` stays allowed — inert, and rich-text bodies embed images
        # that way.
        assert fetcher.fetch("data:text/css,body{color:red}") is not None


# --------------------------------------------------------------------------- #
# ConsentDocument — immutable once consented to                               #
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
class TestConsentDocumentImmutableOnceConsented:
    """PUT/PATCH must not rewrite what members consented to. ``save()``
    recomputes ``body_sha256`` for the new text, so without the guard the
    tamper check stays silent while the stored PDF keeps the old text.
    Drafts nobody consented to yet stay editable."""

    @staticmethod
    def _url(doc: ConsentDocument) -> str:
        return reverse("consent_document-detail", args=[doc.pk])

    @staticmethod
    def _consented_doc() -> ConsentDocument:
        doc = _make_doc(body="Original consented text.")
        ConsentRecord.objects.create(member=MemberFactory(), document=doc)
        return doc

    def test_patch_body_of_consented_document_is_409_and_unchanged(
        self, api_client, tenant
    ):
        doc = self._consented_doc()
        original_sha = doc.body_sha256

        resp = api_client.patch(
            self._url(doc), {"body": "Rewritten text."}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "consent.document_immutable"
        assert resp.data["details"]["fields"] == ["body"]
        doc.refresh_from_db()
        assert doc.body == "Original consented text."
        assert doc.body_sha256 == original_sha

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("title", "Renamed policy"),
            ("kind", "sepa"),
            ("locale", "en"),
            ("version", "v9"),
            ("valid_from", "2026-02-02"),
        ],
    )
    def test_patch_identifying_field_of_consented_document_is_409(
        self, api_client, tenant, field, value
    ):
        doc = self._consented_doc()
        before = ConsentDocument.objects.values(field).get(pk=doc.pk)

        resp = api_client.patch(self._url(doc), {field: value}, format="json")

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["details"]["fields"] == [field]
        assert ConsentDocument.objects.values(field).get(pk=doc.pk) == before

    def test_put_rewrite_of_consented_document_is_409(self, api_client, tenant):
        doc = self._consented_doc()
        payload = {
            "kind": doc.kind,
            "locale": doc.locale,
            "version": doc.version,
            "title": doc.title,
            "valid_from": doc.valid_from.isoformat(),
            "body": "Rewritten via PUT.",
        }

        resp = api_client.put(self._url(doc), payload, format="json")

        assert resp.status_code == status.HTTP_409_CONFLICT
        doc.refresh_from_db()
        assert doc.body == "Original consented text."

    def test_unchanged_values_on_consented_document_are_accepted(
        self, api_client, tenant
    ):
        # A client re-sending the row as it loaded it changes nothing that was
        # consented to, so it must not start failing.
        doc = self._consented_doc()

        resp = api_client.patch(
            self._url(doc),
            {"body": doc.body, "title": doc.title, "version": doc.version},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK

    def test_patch_body_of_draft_is_saved(self, api_client, tenant):
        doc = _make_doc(body="Draft text.")
        old_sha = doc.body_sha256

        resp = api_client.patch(
            self._url(doc), {"body": "Corrected draft text."}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        doc.refresh_from_db()
        assert doc.body == "Corrected draft text."
        assert doc.body_sha256 != old_sha

    @patch("apps.commissioning.services.consent_pdf.render_consent_pdf")
    def test_patch_body_of_draft_rerenders_its_stored_pdf(
        self, mock_render, api_client, tenant
    ):
        mock_render.return_value = ContentFile(b"%PDF-1.4 old text")
        doc = _make_doc(body="Draft text.")
        doc.ensure_pdf()
        mock_render.return_value = ContentFile(b"%PDF-1.4 new text")

        resp = api_client.patch(
            self._url(doc), {"body": "Corrected draft text."}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        doc.refresh_from_db()
        assert mock_render.call_count == 2
        with doc.pdf.open("rb") as handle:
            assert handle.read() == b"%PDF-1.4 new text"
