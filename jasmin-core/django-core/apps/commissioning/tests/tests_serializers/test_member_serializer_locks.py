"""Tests for the ``MemberSerializer`` post-admin-confirmation lock.

Once a Member is admin-confirmed (Mitglied der Genossenschaft per
GenG), two fields become legally fixed:

  * ``birth_date`` — biological fact + GDPR-classified PII. Edits
    after confirmation would falsify the audit trail.
  * ``is_trial``  — the trial → full conversion is one-way; flipping
    back would orphan the assigned Mitgliedsnummer and
    Eintrittsdatum.

The frontend disables these cells when ``record.admin_confirmed`` is
True. That UI lock is a usability hint, not the security boundary —
a tech-savvy office user could POST directly to the API. These tests
lock the SERVER-SIDE guard so that path also fails closed.

Unaffected fields (name, address, email, …) remain editable
forever — real life requires those updates and ``django-auditlog``
already records the diffs.
"""

from __future__ import annotations

import datetime

import pytest
from django.utils import timezone

from apps.commissioning.errors import (
    LockedAfterAdminConfirmation,
    MemberIdentityRequired,
)
from apps.commissioning.serializers import (
    CoopShareSerializer,
    MemberImportSerializer,
    MemberOnboardingSerializer,
    MemberSelfReadSerializer,
    MemberSerializer,
)
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    JasminUserFactory,
    MemberFactory,
)


@pytest.mark.django_db
class TestLocksAfterAdminConfirmation:
    """The lock fires only when ``admin_confirmed=True``. Same field
    edits are allowed on an unconfirmed member, and on a confirmed
    member when the value isn't actually changing (PATCH that includes
    the field but with the existing value — a frontend that re-sends
    the whole row shouldn't trip the guard)."""

    def _make_confirmed(self, **overrides):
        defaults = {
            "is_trial": False,
            "birth_date": datetime.date(1985, 3, 15),
            "admin_confirmed": True,
            "admin_confirmed_at": timezone.now(),
        }
        defaults.update(overrides)
        return MemberFactory(**defaults)

    def test_birth_date_edit_rejected_after_confirmation(self, tenant):
        member = self._make_confirmed()
        serializer = MemberSerializer(
            instance=member,
            data={"birth_date": datetime.date(1990, 1, 1)},
            partial=True,
        )
        with pytest.raises(LockedAfterAdminConfirmation) as exc_info:
            # ``LockedAfterAdminConfirmation`` is a JasminError, not a
            # DRF ValidationError — it propagates straight out of
            # ``is_valid()`` instead of being caught into ``.errors``.
            serializer.is_valid(raise_exception=False)
        assert "birth_date" in exc_info.value.details["locked_fields"]

    def test_is_trial_edit_rejected_after_confirmation(self, tenant):
        member = self._make_confirmed(is_trial=False)
        serializer = MemberSerializer(
            instance=member,
            data={"is_trial": True},
            partial=True,
        )
        with pytest.raises(LockedAfterAdminConfirmation) as exc_info:
            serializer.is_valid(raise_exception=False)
        assert "is_trial" in exc_info.value.details["locked_fields"]

    def test_both_locked_fields_reported_together(self, tenant):
        member = self._make_confirmed()
        serializer = MemberSerializer(
            instance=member,
            data={
                "birth_date": datetime.date(1990, 1, 1),
                "is_trial": True,
            },
            partial=True,
        )
        with pytest.raises(LockedAfterAdminConfirmation) as exc_info:
            serializer.is_valid(raise_exception=False)
        fields = exc_info.value.details["locked_fields"]
        assert set(fields) == {"birth_date", "is_trial"}

    def test_unchanged_value_resubmit_is_allowed(self, tenant):
        """A frontend that re-PATCHes the whole row with unchanged
        ``birth_date`` / ``is_trial`` values must not be rejected —
        the guard fires on actual diffs, not on field presence."""
        member = self._make_confirmed()
        serializer = MemberSerializer(
            instance=member,
            data={
                "birth_date": member.birth_date,
                "is_trial": member.is_trial,
                "first_name": "NewName",
            },
            partial=True,
        )
        assert serializer.is_valid(raise_exception=False), serializer.errors

    def test_editable_fields_remain_editable(self, tenant):
        """Name + address + contact fields stay editable on a
        confirmed member — these legitimately change in real life and
        auditlog tracks the history."""
        member = self._make_confirmed()
        serializer = MemberSerializer(
            instance=member,
            data={
                "first_name": "Maria",
                "last_name": "Müller-Neumann",
                "address": "Hauptstraße 42",
                "email": "maria@example.com",
                "is_active": True,
                "note": "Heiratet im Mai.",
            },
            partial=True,
        )
        assert serializer.is_valid(raise_exception=False), serializer.errors


@pytest.mark.django_db
class TestPreConfirmationFieldsRemainEditable:
    """Before admin confirmation, all fields including ``birth_date``
    and ``is_trial`` must be editable — that's the whole point of the
    pre-confirmation correction window."""

    def test_birth_date_edit_allowed_before_confirmation(self, tenant):
        member = MemberFactory(
            birth_date=datetime.date(1985, 3, 15),
            admin_confirmed=False,
        )
        serializer = MemberSerializer(
            instance=member,
            data={"birth_date": datetime.date(1990, 1, 1)},
            partial=True,
        )
        assert serializer.is_valid(raise_exception=False), serializer.errors

    def test_is_trial_edit_allowed_before_confirmation(self, tenant):
        member = MemberFactory(is_trial=False, admin_confirmed=False)
        serializer = MemberSerializer(
            instance=member,
            data={"is_trial": True},
            partial=True,
        )
        assert serializer.is_valid(raise_exception=False), serializer.errors


@pytest.mark.django_db
class TestUnconditionallyReadOnlyFields:
    """Fields that DRF must silently drop from PATCH payloads — owned
    by dedicated services / flows whose invariants a generic PATCH
    would bypass. Locks ``Meta.read_only_fields`` on the serializer.

    DRF's read-only contract: input for these fields is silently
    discarded (NOT raised as an error), so an over-eager frontend
    that sends the whole row is tolerated. The fact under test is
    that the value never lands in ``validated_data`` and therefore
    never reaches ``.update()`` / ``.save()``.
    """

    @pytest.mark.parametrize(
        "field,value",
        [
            ("member_number", 99999),
            # Writable only through ``MemberOnboardingSerializer`` (tenant
            # onboarding mode) and ``MemberImportSerializer`` (CSV import).
            ("entry_date", datetime.date(2019, 4, 1)),
            ("sepa_consent", timezone.now()),
            ("privacy_consent", timezone.now()),
            ("withdrawal_consent", timezone.now()),
            ("cancelled_at", timezone.now()),
            ("cancelled_effective_at", datetime.date(2030, 12, 31)),
            ("admin_confirmed", True),
            ("admin_confirmed_at", timezone.now()),
            ("trial_converted_at", timezone.now()),
        ],
    )
    def test_field_is_silently_dropped_from_payload(self, tenant, field, value):
        member = MemberFactory(admin_confirmed=False)
        serializer = MemberSerializer(
            instance=member,
            data={field: value, "first_name": "ChangeMe"},
            partial=True,
        )
        assert serializer.is_valid(raise_exception=False), serializer.errors
        # Read-only fields are silently absent from validated_data.
        assert field not in serializer.validated_data
        # Other writes in the same payload still take effect.
        assert serializer.validated_data.get("first_name") == "ChangeMe"


_BANK_KEYS = {
    "iban",
    "account_owner",
    "iban_masked",
    "account_owner_masked",
    "iban_stored",
    "account_owner_stored",
}


@pytest.mark.django_db
class TestMemberRecordsBankColumnsStayInside:
    """A member's bank account is the one of their SEPA mandate. The record's own
    two columns are neither answered nor accepted by any member serializer."""

    @pytest.mark.parametrize(
        "serializer_class",
        [
            MemberSerializer,
            MemberOnboardingSerializer,
            MemberImportSerializer,
            MemberSelfReadSerializer,
        ],
    )
    def test_no_bank_key_is_answered(self, tenant, serializer_class):
        member = MemberFactory(
            iban="DE89370400440532013000", account_owner="Ada Lovelace"
        )
        data = serializer_class(instance=member).data
        assert not _BANK_KEYS & set(data)

    def test_a_member_does_not_read_their_sepa_consent_stamp(self, tenant):
        member = MemberFactory(sepa_consent=timezone.now())
        assert "sepa_consent" not in MemberSelfReadSerializer(instance=member).data

    @pytest.mark.parametrize(
        "serializer_class", [MemberSerializer, MemberOnboardingSerializer]
    )
    def test_bank_details_are_dropped_from_a_write(self, tenant, serializer_class):
        member = MemberFactory(iban="DE89370400440532013000", account_owner="Ada")
        serializer = serializer_class(
            instance=member,
            data={
                "iban": "DE02120300000000202051",
                "account_owner": "Someone Else",
                "first_name": "ChangeMe",
            },
            partial=True,
        )
        assert serializer.is_valid(), serializer.errors
        serializer.save()
        member.refresh_from_db()
        assert member.first_name == "ChangeMe"
        assert member.iban == "DE89370400440532013000"
        assert member.account_owner == "Ada"


@pytest.mark.django_db
class TestMemberUserLinkIsReadOnly:
    """The role-bearing member↔user link must never be set via a generic
    PATCH — relinking/unlinking it would strand ``Role.MEMBER`` on the old user.
    Linking is owned by the create-path service; the field is read-only here."""

    def test_user_field_is_read_only(self, tenant):
        assert MemberSerializer().fields["user"].read_only is True

    def test_user_silently_dropped_from_payload(self, tenant):
        member = MemberFactory(admin_confirmed=False)
        other = JasminUserFactory()
        serializer = MemberSerializer(
            instance=member,
            data={"user": other.pk, "first_name": "ChangeMe"},
            partial=True,
        )
        assert serializer.is_valid(raise_exception=False), serializer.errors
        assert "user" not in serializer.validated_data
        assert serializer.validated_data.get("first_name") == "ChangeMe"


@pytest.mark.django_db
@pytest.mark.django_db
class TestMemberIdentityFloorCoversEveryCreatePath:
    """The floor sits on ``MemberSerializer.validate``, so the office create,
    the onboarding create and the CSV import are all held to it. The import
    matters most: it writes rows in bulk and never passes through the viewset,
    so a floor placed there would leave the bulk path open.

    ``MemberIdentityRequired`` is a ``JasminError``, not a DRF
    ``ValidationError``, so it propagates out of ``is_valid()`` rather than
    collecting into ``.errors``.
    """

    @pytest.mark.parametrize(
        "serializer_class",
        [MemberSerializer, MemberOnboardingSerializer, MemberImportSerializer],
    )
    def test_a_row_naming_nobody_is_refused(self, tenant, serializer_class):
        serializer = serializer_class(data={"city": "Ackerstadt"})

        with pytest.raises(MemberIdentityRequired):
            serializer.is_valid()

    def test_a_member_number_alone_does_not_name_a_row(self, tenant):
        """The import serializer unlocks ``member_number``, but a register
        entry holding only a number still names nobody."""
        serializer = MemberImportSerializer(data={"member_number": 4711})

        with pytest.raises(MemberIdentityRequired):
            serializer.is_valid()

    def test_one_identifying_field_is_enough_on_the_import_path(self, tenant):
        serializer = MemberImportSerializer(
            data={"company_name": "Hofladen GmbH", "member_number": 4712}
        )

        assert serializer.is_valid(), serializer.errors

    def test_an_update_is_unaffected(self, tenant):
        """The stored row already names its holder, and a PATCH carries only
        the field it changes."""
        member = MemberFactory(first_name="Ada", last_name="Lovelace")

        serializer = MemberSerializer(
            instance=member, data={"note": "edited"}, partial=True
        )

        assert serializer.is_valid(), serializer.errors


@pytest.mark.django_db
class TestCoopShareSerializerLocksAuditFields:
    """``CoopShareSerializer``'s GenG §30/§31 audit trail plus its
    cancellation / confirmation / payment columns are owned by dedicated
    services and must be read-only on the API (not freely PATCHable)."""

    @pytest.mark.parametrize(
        "field",
        [
            "cancelled_at",
            "cancelled_effective_at",
            "cancelled_by",
            "admin_confirmed",
            "admin_confirmed_at",
            "admin_confirmed_by",
            "admin_rejected_at",
            "admin_rejection_reason",
            "payback_due_date",
        ],
    )
    def test_audit_field_is_read_only(self, tenant, field):
        serializer = CoopShareSerializer()
        # The field must EXIST on the serializer (guards against a false green
        # where a renamed field is "absent" rather than "locked")…
        assert field in serializer.fields, f"{field} is not a CoopShare field"
        # …and be read-only.
        assert serializer.fields[field].read_only is True

    def test_amount_remains_writable(self, tenant):
        # Sanity: the lockdown didn't accidentally freeze a legitimately
        # editable column (the equity amount is still settable on create/edit).
        share = CoopShareFactory()
        serializer = CoopShareSerializer(
            instance=share, data={"amount_of_coop_shares": 3}, partial=True
        )
        assert serializer.is_valid(raise_exception=False), serializer.errors
        assert serializer.validated_data.get("amount_of_coop_shares") == 3
