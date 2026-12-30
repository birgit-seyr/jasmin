"""Tests for ``my_data_views`` — the member/customer self-edit surface.

Each endpoint must:
  * 401 when anonymous
  * 404 when the authenticated user has no matching profile row
  * round-trip the editable fields under PATCH
  * never echo encrypted columns (IBAN / account_owner) as plaintext
  * silently drop any field outside the allowlist
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
import time_machine
from django.conf import settings
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.commissioning.models import (
    CapacityReservation,
    ConsentDocument,
    ConsentKind,
    ConsentRecord,
    ContactEntity,
    CoopShare,
    Member,
    Subscription,
)
from apps.commissioning.services.data_import import import_rows_from_csv
from apps.commissioning.tests.factories import (
    ContactEntityFactory,
    CoopShareFactory,
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    JasminUserFactory,
    MemberFactory,
    OrderFactory,
    PaymentCycleFactory,
    ResellerFactory,
    ShareTypeVariationFactory,
    ShareTypeVariationGrossPriceFactory,
    SubscriptionFactory,
)
from apps.commissioning.views.my_data_views import (
    MyCoopShareSubscribeView,
    MySubscriptionSubscribeView,
)

URL_MY_MEMBER = reverse("my_member_data")
URL_MY_CUSTOMER = reverse("my_customer_data")
URL_COOP_SUBSCRIBE = reverse("my_coop_shares_subscribe")
URL_SUB_SUBSCRIBE = reverse("my_subscriptions_subscribe")
URL_MEMBERSHIP_CANCEL = reverse("my_membership_cancel")


def _client_for(user) -> APIClient:
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _step_up_client_for(user) -> APIClient:
    """Client whose token carries a fresh ``step_up_verified_at`` claim —
    needed to change the SEPA fields (``iban`` / ``account_owner``), which
    are step-up gated on the self-edit surface."""
    from apps.commissioning.tests.conftest import make_step_up_token

    c = APIClient()
    c.force_authenticate(user=user, token=make_step_up_token(user))
    return c


# ---------------------------------------------------------------------------
# my_member_data
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestMyMemberDataGet:
    def test_anonymous_returns_401(self, anon_client, tenant):
        assert anon_client.get(URL_MY_MEMBER).status_code == (
            status.HTTP_401_UNAUTHORIZED
        )

    def test_user_without_member_returns_404(self, member_user, tenant):
        client = _client_for(member_user)
        resp = client.get(URL_MY_MEMBER)
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_returns_editable_and_readonly_fields(self, member_user, tenant):
        member = MemberFactory(
            user=member_user,
            first_name="Ada",
            last_name="Lovelace",
            address="Boulevard 1",
            zip_code="10115",
            city="Berlin",
            country="DE",
            iban="DE89370400440532013000",
            account_owner="Ada Lovelace",
            is_trial=False,
        )
        CoopShareFactory(
            member=member, amount_of_coop_shares=1, value_one_coop_share=100
        )
        CoopShareFactory(
            member=member, amount_of_coop_shares=2, value_one_coop_share=120
        )

        resp = _client_for(member_user).get(URL_MY_MEMBER)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.data
        assert data["first_name"] == "Ada"
        assert data["member_number"] == member.member_number
        assert data["is_trial"] is False
        # Encrypted columns surface only as boolean indicators.
        assert data["iban_stored"] is True
        assert data["account_owner_stored"] is True
        assert "iban" not in data
        assert "account_owner" not in data
        # Coop shares are projected.
        assert len(data["coop_shares"]) == 2
        amounts = sorted(
            (Decimal(str(s["amount_of_coop_shares"])), s["value_one_coop_share"])
            for s in data["coop_shares"]
        )
        # Each share with the value it was subscribed at.
        assert amounts == [(Decimal("1.00"), 100), (Decimal("2.00"), 120)]

    @pytest.mark.parametrize("confirmed", [True, False])
    def test_says_whether_the_office_has_confirmed_the_member(
        self, member_user, tenant, confirmed
    ):
        MemberFactory(user=member_user, admin_confirmed=confirmed)

        resp = _client_for(member_user).get(URL_MY_MEMBER)

        assert resp.data["admin_confirmed"] is confirmed


@pytest.mark.django_db
class TestMyMemberDataPatch:
    def test_patches_address_and_returns_fresh_state(self, member_user, tenant):
        MemberFactory(user=member_user, address="Old", city="Munich")
        client = _client_for(member_user)

        resp = client.patch(
            URL_MY_MEMBER,
            data={"address": "Neue Strasse 1", "city": "Hamburg"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["address"] == "Neue Strasse 1"
        assert resp.data["city"] == "Hamburg"

        member = Member.objects.get(user=member_user)
        assert member.address == "Neue Strasse 1"
        assert member.city == "Hamburg"

    def test_member_cannot_set_membership_paper_received(self, member_user, tenant):
        # ``membership_paper_received_at`` is an office-only receipt stamp and
        # is NOT in the member self-edit allowlist, so a self-PATCH silently
        # ignores it (a member must not be able to record their own paper).
        MemberFactory(user=member_user)
        resp = _client_for(member_user).patch(
            URL_MY_MEMBER,
            data={"membership_paper_received_at": "2026-06-30"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        member = Member.objects.get(user=member_user)
        assert member.membership_paper_received_at is None

    def test_confirmed_member_cannot_change_birth_date(self, member_user, tenant):
        # birth_date is GenG-locked once the member is admin-confirmed,
        # on the self-edit surface too (not just the office serializer).
        import datetime

        MemberFactory(
            user=member_user,
            admin_confirmed=True,
            birth_date=datetime.date(1990, 1, 1),
        )
        resp = _client_for(member_user).patch(
            URL_MY_MEMBER,
            data={"birth_date": "1991-02-02"},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        member = Member.objects.get(user=member_user)
        assert member.birth_date == datetime.date(1990, 1, 1)  # unchanged

    def test_unconfirmed_member_can_change_birth_date(self, member_user, tenant):
        import datetime

        MemberFactory(
            user=member_user,
            admin_confirmed=False,
            birth_date=datetime.date(1990, 1, 1),
        )
        resp = _client_for(member_user).patch(
            URL_MY_MEMBER,
            data={"birth_date": "1991-02-02"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        member = Member.objects.get(user=member_user)
        assert member.birth_date == datetime.date(1991, 2, 2)

    def test_patches_iban_returns_stored_indicator(self, member_user, tenant):
        MemberFactory(user=member_user, iban=None)
        # Changing the IBAN is step-up gated — use a step-up-authenticated
        # client so the request gets past the gate to the write.
        client = _step_up_client_for(member_user)

        resp = client.patch(
            URL_MY_MEMBER,
            data={"iban": "DE89370400440532013000"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["iban_stored"] is True
        # Plaintext never crosses the wire.
        assert "iban" not in resp.data

        # …but the value did persist (decryption is transparent on read).
        member = Member.objects.get(user=member_user)
        assert member.iban == "DE89370400440532013000"

    def test_iban_change_without_step_up_is_blocked(self, member_user, tenant):
        """A SEPA-field change on a session WITHOUT a fresh step-up claim is
        rejected before any write — closes the hijacked-session
        mandate-redirect vector."""
        MemberFactory(user=member_user, iban=None)
        resp = _client_for(member_user).patch(
            URL_MY_MEMBER,
            data={"iban": "DE89370400440532013000"},
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "auth.step_up_required"
        # Nothing persisted.
        assert Member.objects.get(user=member_user).iban in (None, "")

    def test_unchanged_iban_does_not_require_step_up(self, member_user, tenant):
        """Re-submitting the SAME stored IBAN (e.g. a form that round-trips
        every field) must NOT demand step-up — the gate fires only on an
        actual change."""
        MemberFactory(user=member_user, iban="DE89370400440532013000")
        resp = _client_for(member_user).patch(
            URL_MY_MEMBER,
            data={"iban": "DE89370400440532013000", "first_name": "Ada"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert Member.objects.get(user=member_user).first_name == "Ada"

    def test_rejects_invalid_iban(self, member_user, tenant):
        MemberFactory(user=member_user)
        resp = _step_up_client_for(member_user).patch(
            URL_MY_MEMBER,
            data={"iban": "not-an-iban"},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        # The tenant wraps validation errors in a standard envelope:
        # ``{"code": "validation_error", "details": {<field>: [...]},
        # "field": <first-field>, "message": ...}``.
        assert "iban" in resp.data["details"]

    def test_silently_drops_disallowed_fields(self, member_user, tenant):
        member = MemberFactory(user=member_user, is_trial=False, member_number=4242)
        resp = _client_for(member_user).patch(
            URL_MY_MEMBER,
            data={
                "first_name": "Ada",
                # All of these are NOT in the allowlist — must not change.
                "is_trial": True,
                "is_active": False,
                "member_number": 9999,
                "entry_date": "1900-01-01",
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK

        member.refresh_from_db()
        assert member.first_name == "Ada"  # allowed field DID save
        assert member.is_trial is False  # disallowed — unchanged
        assert member.is_active is True
        assert member.member_number == 4242

    def test_the_email_is_not_self_editable(self, member_user, tenant):
        """The email is the address the co-op writes to and the GDPR export
        is keyed on, so only the office changes it. A client that still sends
        it gets its other changes saved."""
        member = MemberFactory(user=member_user, email="ada@example.com")
        resp = _client_for(member_user).patch(
            URL_MY_MEMBER,
            data={"email": "office@example.com", "city": "Hamburg"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["email"] == "ada@example.com"

        member.refresh_from_db()
        assert member.email == "ada@example.com"
        assert member.city == "Hamburg"

    def test_other_user_cannot_patch_my_member(self, member_user, tenant):
        # A member-A user must not be able to mutate member-B by some
        # query trick. The endpoint resolves the target from the JWT
        # only, so there's no addressable other-row.
        target = MemberFactory(first_name="Untouched")
        MemberFactory(user=member_user, first_name="Self")

        _client_for(member_user).patch(
            URL_MY_MEMBER,
            data={"first_name": "Hijacked"},
            format="json",
        )
        target.refresh_from_db()
        assert target.first_name == "Untouched"


# ---------------------------------------------------------------------------
# my_customer_data
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestMyCustomerDataGet:
    def test_anonymous_returns_401(self, anon_client, tenant):
        assert anon_client.get(URL_MY_CUSTOMER).status_code == (
            status.HTTP_401_UNAUTHORIZED
        )

    def test_user_without_reseller_returns_404(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        resp = _client_for(customer_user).get(URL_MY_CUSTOMER)
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_returns_contact_plus_customer_number(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory(
            company_name="Acme GmbH",
            first_name="Eve",
            last_name="Customer",
            address="Hauptstr. 5",
            zip_code="80331",
            city="Munich",
            email="eve@example.com",
            iban="DE89370400440532013000",
        )
        reseller = ResellerFactory(
            linked_user=customer_user, contact=contact, customer_number=4711
        )

        resp = _client_for(customer_user).get(URL_MY_CUSTOMER)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.data
        assert data["company_name"] == "Acme GmbH"
        assert data["email"] == "eve@example.com"
        assert data["customer_number"] == reseller.customer_number
        assert data["iban_stored"] is True
        assert "iban" not in data


@pytest.mark.django_db
class TestMyCustomerDataPatch:
    def test_patches_contact_fields(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory(address="Old", phone="123", city="Munich")
        ResellerFactory(linked_user=customer_user, contact=contact)

        resp = _client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={"address": "Markt 9", "phone": "+49 30 99 99 99"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["address"] == "Markt 9"
        assert resp.data["phone"] == "+49 30 99 99 99"

        contact.refresh_from_db()
        assert contact.address == "Markt 9"
        assert contact.phone == "+49 30 99 99 99"

    def test_customer_iban_change_requires_step_up(self, tenant):
        """The customer's bank details (ContactEntity.iban) are step-up
        gated too — a session without a fresh claim cannot reroute the
        mandate."""
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory(iban="DE89370400440532013000")
        ResellerFactory(linked_user=customer_user, contact=contact)

        resp = _client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={"iban": "DE89370400440532099999"},
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "auth.step_up_required"
        contact.refresh_from_db()
        assert contact.iban == "DE89370400440532013000"  # unchanged

    def test_does_not_touch_reseller_invoice_fields(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory()
        reseller = ResellerFactory(
            linked_user=customer_user,
            contact=contact,
            customer_number=4711,
            invoice_name="LOCKED",
            invoice_city="LOCKED-CITY",
        )

        _client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={
                "company_name": "Brand new",
                # These three must be ignored: they live on Reseller, not
                # in the allowlist, and the endpoint targets ContactEntity.
                "invoice_name": "PWNED",
                "invoice_city": "PWNED-CITY",
                "customer_number": 9999,
            },
            format="json",
        )

        reseller.refresh_from_db()
        assert reseller.invoice_name == "LOCKED"
        assert reseller.invoice_city == "LOCKED-CITY"
        assert reseller.customer_number == 4711
        # The allowed field made it through.
        assert ContactEntity.objects.get(pk=contact.pk).company_name == "Brand new"

    def test_a_customer_in_use_can_t_change_name_or_address(self, tenant):
        """The office's lock on a reseller's name and address holds for the
        customer's own form too."""
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory(company_name="Acme GmbH", city="Munich")
        reseller = ResellerFactory(linked_user=customer_user, contact=contact)
        OrderFactory(reseller=reseller)
        client = _client_for(customer_user)

        assert client.get(URL_MY_CUSTOMER).data["name_and_address_locked"] is True
        resp = client.patch(
            URL_MY_CUSTOMER,
            data={"company_name": "Other Firm AG", "phone": "0171 1"},
            format="json",
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "reseller.field_locked"
        assert resp.data["field"] == "company_name"
        contact.refresh_from_db()
        assert contact.company_name == "Acme GmbH"
        assert contact.phone != "0171 1"

    def test_a_customer_in_use_still_saves_the_form_with_its_stored_name(self, tenant):
        """The form sends every field: the locked ones unchanged don't refuse
        the save of the others."""
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory(company_name="Acme GmbH", city="Munich")
        reseller = ResellerFactory(linked_user=customer_user, contact=contact)
        OrderFactory(reseller=reseller)

        resp = _client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={
                "company_name": "Acme GmbH",
                "city": "Munich",
                "country": "AT",
                "phone": "0171 1",
            },
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        contact.refresh_from_db()
        assert contact.phone == "0171 1"
        assert contact.country == "AT"

    def test_a_customer_not_in_use_is_told_the_name_is_open(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        ResellerFactory(linked_user=customer_user)

        resp = _client_for(customer_user).get(URL_MY_CUSTOMER)

        assert resp.data["name_and_address_locked"] is False


# ---------------------------------------------------------------------------
# my_coop_shares/subscribe — member self-service coop-share subscription
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestMyCoopShareSubscribe:
    @staticmethod
    def _settings(tenant, **kwargs):
        """Current TenantSettings (value_one_coop_share defaults to 100)."""
        import datetime

        from django.utils import timezone

        from apps.shared.tenants.models import TenantSettings

        return TenantSettings.objects.create(
            tenant=tenant,
            valid_from=timezone.now() - datetime.timedelta(seconds=1),
            **kwargs,
        )

    def test_anonymous_returns_401(self, anon_client, tenant):
        resp = anon_client.post(
            URL_COOP_SUBSCRIBE, {"amount_of_coop_shares": 3}, format="json"
        )
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

    def test_user_without_member_returns_404(self, member_user, tenant):
        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE, {"amount_of_coop_shares": 3}, format="json"
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_self_subscribe_creates_unconfirmed_share(self, member_user, tenant):
        self._settings(tenant)
        member = MemberFactory(user=member_user, is_trial=False)
        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE, {"amount_of_coop_shares": 5}, format="json"
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        # Exactly one share, owned by the caller, pending office confirmation.
        share = CoopShare.objects.get(member=member)
        assert share.amount_of_coop_shares == 5
        assert share.admin_confirmed is False
        assert resp.data["admin_confirmed"] is False

    def test_self_subscribe_ignores_client_supplied_member(self, member_user, tenant):
        """A member cannot subscribe shares onto another member's account —
        the member is resolved from the token, never from the payload."""
        self._settings(tenant)
        me = MemberFactory(user=member_user, is_trial=False)
        someone_else = MemberFactory()
        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE,
            {"amount_of_coop_shares": 4, "member": str(someone_else.id)},
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert CoopShare.objects.filter(member=someone_else).count() == 0
        assert CoopShare.objects.filter(member=me).count() == 1

    def test_value_not_configured_is_rejected(self, member_user, tenant):
        # No TenantSettings → no per-share value → refuse (never
        # persist a 0-valued share).
        MemberFactory(user=member_user, is_trial=False)
        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE, {"amount_of_coop_shares": 5}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "coop_share.value_not_configured"
        assert CoopShare.objects.count() == 0

    @staticmethod
    def _coop_contract_doc():
        """A currently-active coop-share ConsentDocument."""
        import datetime

        return ConsentDocument.objects.create(
            kind=ConsentKind.COOP_CONTRACT,
            locale="de",
            version="v1",
            valid_from=datetime.date(2026, 1, 1),
            body="Zeichnungsvertrag — Bedingungen …",
        )

    def test_contract_agreement_required_when_doc_published(self, member_user, tenant):
        # A published coop-share contract requires affirmative consent.
        self._settings(tenant)
        self._coop_contract_doc()
        MemberFactory(user=member_user, is_trial=False)

        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE, {"amount_of_coop_shares": 5}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "coop_share.contract_agreement_required"
        assert CoopShare.objects.count() == 0

    def test_contract_agreement_recorded_as_consent(self, member_user, tenant):
        self._settings(tenant)
        doc = self._coop_contract_doc()
        member = MemberFactory(user=member_user, is_trial=False)

        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE,
            {"amount_of_coop_shares": 5, "agreed_to_contract": True},
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        # A versioned, revocable ConsentRecord proves the agreement (DSGVO Art. 7).
        assert ConsentRecord.objects.filter(
            member=member, document=doc, revoked_at__isnull=True
        ).exists()

    def test_contract_required_when_published_only_in_other_locale(
        self, member_user, tenant
    ):
        # Fail closed: a COOP_CONTRACT published ONLY under a non-de locale must
        # STILL require agreement. A lookup hardcoded to locale="de" would find
        # nothing and silently let the subscribe through with no consent recorded.
        import datetime

        self._settings(tenant)
        ConsentDocument.objects.create(
            kind=ConsentKind.COOP_CONTRACT,
            locale="en",
            version="v1",
            valid_from=datetime.date(2026, 1, 1),
            body="contract (en only)",
        )
        MemberFactory(user=member_user, is_trial=False)

        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE, {"amount_of_coop_shares": 5}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "coop_share.contract_agreement_required"
        assert CoopShare.objects.count() == 0

    def test_below_min_is_rejected_for_confirmed_member(self, member_user, tenant):
        """A confirmed (non-trial) member is bound by the tenant min/max
        window — the model's clean() enforces it on create."""
        import datetime

        from django.utils import timezone

        from apps.shared.tenants.models import TenantSettings

        TenantSettings.objects.create(
            tenant=tenant,
            valid_from=timezone.now() - datetime.timedelta(seconds=1),
            min_number_coop_shares=3,
            max_number_coop_shares=100,
        )
        MemberFactory(user=member_user, is_trial=False, admin_confirmed=True)
        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE, {"amount_of_coop_shares": 1}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_invalid_amount_is_rejected(self, member_user, tenant):
        MemberFactory(user=member_user, is_trial=False)
        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE, {"amount_of_coop_shares": 0}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_cancelled_member_cannot_subscribe(self, member_user, tenant):
        # A member who has initiated their exit must not re-introduce
        # live equity by self-subscribing new shares.
        from django.utils import timezone

        MemberFactory(user=member_user, is_trial=False, cancelled_at=timezone.now())
        resp = _client_for(member_user).post(
            URL_COOP_SUBSCRIBE, {"amount_of_coop_shares": 1}, format="json"
        )
        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "member.already_cancelled"


# ---------------------------------------------------------------------------
# my_subscriptions/subscribe — member self-service subscription (abo)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestMySubscriptionSubscribe:
    def _setup(self):
        """A variation with a current gross price, a payment cycle, a DSD."""
        variation = ShareTypeVariationFactory()
        ShareTypeVariationGrossPriceFactory(share_type_variation=variation)
        return variation, PaymentCycleFactory(), DeliveryStationDayFactory()

    def _payload(self, variation, payment_cycle, dsd, **over):
        data = {
            "share_type_variation": str(variation.id),
            "quantity": 1,
            "payment_cycle": str(payment_cycle.id),
            "valid_from": "2026-04-06",  # the suite's Monday
            "valid_until": "2026-12-27",  # a Sunday (term end; no open-ended subs)
            "default_delivery_station_day": str(dsd.id),
        }
        data.update(over)
        return data

    def test_anonymous_returns_401(self, anon_client, tenant):
        resp = anon_client.post(URL_SUB_SUBSCRIBE, {}, format="json")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

    def test_user_without_member_returns_404(self, member_user, tenant):
        resp = _client_for(member_user).post(URL_SUB_SUBSCRIBE, {}, format="json")
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_cancelled_member_cannot_subscribe(self, member_user, tenant):
        # A departing member must not self-subscribe a new abo (which
        # would reserve capacity + materialise on confirm). The gate fires
        # before serializer validation, so an empty body still 409s.
        from django.utils import timezone

        MemberFactory(user=member_user, is_trial=False, cancelled_at=timezone.now())
        resp = _client_for(member_user).post(URL_SUB_SUBSCRIBE, {}, format="json")
        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "member.already_cancelled"

    def test_self_subscribe_creates_draft(self, member_user, tenant):
        member = MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._setup()
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(variation, payment_cycle, dsd),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        # Created as a draft (pending office confirmation), not trial.
        assert resp.data["admin_confirmed"] is False
        sub = Subscription.objects.get(member=member)
        assert sub.admin_confirmed is False
        assert sub.is_trial is False

    # ---- Start without a lead time ----
    def _no_lead_time(self, tenant):
        from django.utils import timezone

        from apps.shared.tenants.models import TenantSettings

        return TenantSettings.objects.create(
            tenant=tenant,
            valid_from=timezone.now() - datetime.timedelta(seconds=1),
            min_weeks_from_creation_to_start_delivery=0,
        )

    def test_a_past_start_is_refused_without_a_lead_time(self, member_user, tenant):
        self._no_lead_time(tenant)
        MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._setup()

        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(variation, payment_cycle, dsd, valid_from="2026-03-30"),
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "subscription.start_too_soon"
        assert resp.data["details"]["earliest"] == "2026-04-06"
        assert Subscription.objects.count() == 0

    def test_this_monday_is_accepted_without_a_lead_time(self, member_user, tenant):
        self._no_lead_time(tenant)
        member = MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._setup()

        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(variation, payment_cycle, dsd),
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert Subscription.objects.get(member=member).valid_from == datetime.date(
            2026, 4, 6
        )

    # ---- Term end ----
    def _one_year_terms(self, tenant):
        from django.utils import timezone

        from apps.shared.tenants.models import TenantSettings

        return TenantSettings.objects.create(
            tenant=tenant,
            valid_from=timezone.now() - datetime.timedelta(seconds=1),
            subscriptions_end_after_one_year=True,
            subscriptions_end_at_end_of_season=False,
        )

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_end_after_the_term_is_refused(self, member_user, tenant):
        MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._setup()
        self._one_year_terms(tenant)
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            # A one-year term from 2026-07-20 ends on 2027-07-25.
            self._payload(
                variation,
                payment_cycle,
                dsd,
                valid_from="2026-07-20",
                valid_until="2029-07-22",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "subscription.end_beyond_term"
        assert resp.data["details"]["latest"] == "2027-07-25"
        assert not Subscription.objects.filter(member__user=member_user).exists()

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_end_before_the_term_ends_is_accepted(self, member_user, tenant):
        # The subscribe form ends the term early where the share size's own
        # validity ends first.
        member = MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._setup()
        self._one_year_terms(tenant)
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                valid_from="2026-07-20",
                valid_until="2026-12-27",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert Subscription.objects.get(member=member).valid_until == datetime.date(
            2026, 12, 27
        )

    # ---- Solidarity pricing ----
    def _enable_solidarity(self, tenant, allows=True):
        import datetime

        from django.utils import timezone

        from apps.shared.tenants.models import TenantSettings

        return TenantSettings.objects.create(
            tenant=tenant,
            valid_from=timezone.now() - datetime.timedelta(seconds=1),
            allows_solidarity_pricing=allows,
        )

    def _solidarity_setup(self):
        variation = ShareTypeVariationFactory()
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=variation,
            price_per_delivery=Decimal("10.00"),
            solidarity_min_price_per_delivery=Decimal("7.00"),
        )
        return variation, PaymentCycleFactory(), DeliveryStationDayFactory()

    def test_solidarity_off_forces_reference_price(self, member_user, tenant):
        # No solidarity setting → a member-submitted price is ignored; the
        # variation's reference price (10.00) is forced.
        member = MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._solidarity_setup()
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(variation, payment_cycle, dsd, price_per_delivery="5.00"),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        sub = Subscription.objects.get(member=member)
        assert sub.price_per_delivery == Decimal("10.00")

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_solidarity_on_accepts_price_at_or_above_floor(self, member_user, tenant):
        member = MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._solidarity_setup()
        self._enable_solidarity(tenant)
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            # Enabling settings activates the start lead-time, so use a future
            # Monday >= today + lead weeks.
            self._payload(
                variation,
                payment_cycle,
                dsd,
                price_per_delivery="8.00",
                valid_from="2026-07-20",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        sub = Subscription.objects.get(member=member)
        assert sub.price_per_delivery == Decimal("8.00")

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_solidarity_on_rejects_price_below_floor(self, member_user, tenant):
        MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._solidarity_setup()
        self._enable_solidarity(tenant)
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                price_per_delivery="5.00",
                valid_from="2026-07-20",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "subscription.solidarity_price_below_minimum"

    # ---- Solidarity pricing: date-resolution (floor is looked up at the
    # subscription's valid_from, not today). ShareTypeVariationGrossPrice is
    # time-bound — one window per variation, each with its own floor — so the
    # floor effective on a FUTURE valid_from can legitimately exceed today's.
    @staticmethod
    def _two_window_setup():
        """One variation with two non-overlapping gross-price windows:

          * current  ``[2026-06-29, 2026-07-19]`` floor 7.00
          * future   ``[2026-07-20, ∞)``          floor 9.00

        A subscription starting 2026-07-20 must be governed by the FUTURE
        window's higher floor (9.00), not today's (7.00). The current window
        carries an explicit ``valid_until`` so the future window's auto-
        succession (TimeBoundMixin closes an OPEN predecessor) leaves it alone.
        """
        import datetime

        variation = ShareTypeVariationFactory()
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=variation,
            valid_from=datetime.date(2026, 6, 29),  # Monday
            valid_until=datetime.date(2026, 7, 19),  # Sunday
            price_per_delivery=Decimal("10.00"),
            solidarity_min_price_per_delivery=Decimal("7.00"),
        )
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=variation,
            valid_from=datetime.date(2026, 7, 20),  # Monday (== valid_from)
            price_per_delivery=Decimal("12.00"),
            solidarity_min_price_per_delivery=Decimal("9.00"),
        )
        return variation, PaymentCycleFactory(), DeliveryStationDayFactory()

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_solidarity_future_window_floor_rejects_below_future_floor(
        self, member_user, tenant
    ):
        # 8.00 clears TODAY's floor (7.00) but is below the FUTURE window's
        # floor (9.00) governing the chosen 2026-07-20 start. Proves the floor
        # is resolved at ``valid_from``, not at today — a today-anchored lookup
        # would wrongly accept 8.00.
        MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._two_window_setup()
        self._enable_solidarity(tenant)
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                price_per_delivery="8.00",
                valid_from="2026-07-20",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "subscription.solidarity_price_below_minimum"
        assert Subscription.objects.count() == 0

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_solidarity_future_window_floor_accepts_at_future_floor(
        self, member_user, tenant
    ):
        # 9.00 == the future window's floor → accepted, and the stored price is
        # the chosen 9.00 (not today-window's reference). Lower bound of the
        # future window enforced exactly.
        member = MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._two_window_setup()
        self._enable_solidarity(tenant)
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                price_per_delivery="9.00",
                valid_from="2026-07-20",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        sub = Subscription.objects.get(member=member)
        assert sub.price_per_delivery == Decimal("9.00")

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_solidarity_off_forces_future_window_reference_price(
        self, member_user, tenant
    ):
        # Solidarity OFF: the member-submitted price is ignored and the
        # reference price of the window effective AT valid_from (the future
        # 12.00), NOT today's window (10.00), is forced.
        member = MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._two_window_setup()
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                price_per_delivery="5.00",
                valid_from="2026-07-20",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        sub = Subscription.objects.get(member=member)
        assert sub.price_per_delivery == Decimal("12.00")

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_solidarity_future_only_window_is_subscribable(self, member_user, tenant):
        # A variation whose ONLY priced window starts in the future (nothing
        # active today). A today-anchored lookup would raise
        # ``subscription.no_active_price``; resolving at valid_from makes it
        # subscribable and snapshots the future window's price.
        import datetime

        member = MemberFactory(user=member_user)
        variation = ShareTypeVariationFactory()
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=variation,
            valid_from=datetime.date(2026, 7, 20),  # Monday, in the future
            price_per_delivery=Decimal("11.00"),
            solidarity_min_price_per_delivery=Decimal("8.00"),
        )
        payment_cycle, dsd = PaymentCycleFactory(), DeliveryStationDayFactory()
        self._enable_solidarity(tenant)
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                price_per_delivery="8.50",
                valid_from="2026-07-20",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        sub = Subscription.objects.get(member=member)
        assert sub.price_per_delivery == Decimal("8.50")

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_solidarity_on_null_floor_falls_back_to_reference(
        self, member_user, tenant
    ):
        # Floor is NULL → the guard floors at the reference price (10.00). A
        # below-reference price is rejected even though no explicit floor is
        # set. Exercises the ``solidarity_min or price_per_delivery`` fallback
        # branch (the existing tests all set an explicit floor).
        MemberFactory(user=member_user)
        variation = ShareTypeVariationFactory()
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=variation,
            price_per_delivery=Decimal("10.00"),
            # solidarity_min_price_per_delivery left NULL (factory default).
        )
        payment_cycle, dsd = PaymentCycleFactory(), DeliveryStationDayFactory()
        self._enable_solidarity(tenant)
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                price_per_delivery="6.00",
                valid_from="2026-07-20",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "subscription.solidarity_price_below_minimum"

    # ---- Office path: the shared SubscriptionSerializer floor guard applies to
    # the office abos-create too (it does NOT distinguish member vs office —
    # with solidarity ON, a below-floor office price is rejected just the same).
    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_office_solidarity_on_rejects_below_floor(self, api_client, tenant):
        variation, payment_cycle, dsd = self._two_window_setup()
        self._enable_solidarity(tenant)
        member = MemberFactory()
        resp = api_client.post(
            reverse("abos-list"),
            {
                "member": str(member.id),
                "share_type_variation": str(variation.id),
                "quantity": 1,
                "payment_cycle": str(payment_cycle.id),
                "valid_from": "2026-07-20",
                "valid_until": "2026-12-27",
                "default_delivery_station_day": str(dsd.id),
                "is_trial": False,
                # 8.00 clears today's 7.00 floor but is below the future
                # window's 9.00 floor governing the 2026-07-20 start.
                "price_per_delivery": "8.00",
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "subscription.solidarity_price_below_minimum"
        assert Subscription.objects.count() == 0

    @time_machine.travel(datetime.date(2026, 6, 29), tick=False)
    def test_office_solidarity_on_accepts_at_floor(self, api_client, tenant):
        variation, payment_cycle, dsd = self._two_window_setup()
        self._enable_solidarity(tenant)
        member = MemberFactory()
        resp = api_client.post(
            reverse("abos-list"),
            {
                "member": str(member.id),
                "share_type_variation": str(variation.id),
                "quantity": 1,
                "payment_cycle": str(payment_cycle.id),
                "valid_from": "2026-07-20",
                "valid_until": "2026-12-27",
                "default_delivery_station_day": str(dsd.id),
                "is_trial": False,
                "price_per_delivery": "9.00",  # == future window floor
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        sub = Subscription.objects.get(member=member)
        assert sub.price_per_delivery == Decimal("9.00")

    # ---- Model guard: ShareTypeVariationGrossPrice.clean() rejects a floor
    # above the reference price. Load-bearing via TimeBoundMixin.save() →
    # full_clean(); a refactor dropping that call silently disables it.
    def test_gross_price_clean_rejects_floor_above_reference(self, tenant):
        from django.core.exceptions import ValidationError

        from apps.commissioning.models import ShareTypeVariationGrossPrice

        variation = ShareTypeVariationFactory()
        bad_price = ShareTypeVariationGrossPrice(
            share_type_variation=variation,
            price_per_delivery=Decimal("10.00"),
            solidarity_min_price_per_delivery=Decimal("11.00"),  # > reference
            tax_rate=Decimal("7.00"),
        )
        with pytest.raises(ValidationError) as exc:
            bad_price.full_clean()
        assert "solidarity_min_price_per_delivery" in exc.value.message_dict

    def test_gross_price_clean_allows_floor_equal_to_reference(self, tenant):
        # Floor == reference is the boundary case — allowed (the guard rejects
        # strictly greater). save() runs full_clean(), so a successful save
        # proves clean() let it through.
        import datetime

        from apps.commissioning.models import ShareTypeVariationGrossPrice

        variation = ShareTypeVariationFactory()
        price = ShareTypeVariationGrossPrice(
            share_type_variation=variation,
            valid_from=datetime.date(2026, 1, 5),  # Monday
            price_per_delivery=Decimal("10.00"),
            solidarity_min_price_per_delivery=Decimal("10.00"),  # == reference
            tax_rate=Decimal("7.00"),
        )
        price.save()  # full_clean() inside save() must not raise
        assert price.pk is not None

    def test_gross_price_clean_rejects_trial_floor_above_trial_reference(self, tenant):
        # The trial pair carries the same invariant as the regular pair: the
        # trial solidarity floor cannot exceed the trial reference price.
        from django.core.exceptions import ValidationError

        from apps.commissioning.models import ShareTypeVariationGrossPrice

        variation = ShareTypeVariationFactory()
        bad_price = ShareTypeVariationGrossPrice(
            share_type_variation=variation,
            price_per_delivery=Decimal("10.00"),
            price_per_delivery_if_trial=Decimal("6.00"),
            solidarity_min_price_per_delivery_if_trial=Decimal("7.00"),  # > trial ref
            tax_rate=Decimal("7.00"),
        )
        with pytest.raises(ValidationError) as exc:
            bad_price.full_clean()
        assert "solidarity_min_price_per_delivery_if_trial" in exc.value.message_dict

    def test_gross_price_clean_rejects_trial_floor_without_reference(self, tenant):
        # A trial floor with NO trial reference is a silent footgun: the floor
        # would be discarded (enforcement gates on the trial reference), so
        # clean() rejects it at config time instead of letting it vanish.
        from django.core.exceptions import ValidationError

        from apps.commissioning.models import ShareTypeVariationGrossPrice

        variation = ShareTypeVariationFactory()
        bad_price = ShareTypeVariationGrossPrice(
            share_type_variation=variation,
            price_per_delivery=Decimal("10.00"),
            # price_per_delivery_if_trial left NULL...
            solidarity_min_price_per_delivery_if_trial=Decimal("5.00"),  # ...orphaned
            tax_rate=Decimal("7.00"),
        )
        with pytest.raises(ValidationError) as exc:
            bad_price.full_clean()
        assert "solidarity_min_price_per_delivery_if_trial" in exc.value.message_dict

    def test_gross_price_clean_allows_trial_pair_both_set(self, tenant):
        # A fully-set trial pair with floor <= reference saves cleanly — the
        # complement of the two trial rejection guards.
        import datetime

        from apps.commissioning.models import ShareTypeVariationGrossPrice

        variation = ShareTypeVariationFactory()
        price = ShareTypeVariationGrossPrice(
            share_type_variation=variation,
            valid_from=datetime.date(2026, 1, 5),  # Monday
            price_per_delivery=Decimal("10.00"),
            price_per_delivery_if_trial=Decimal("6.00"),
            solidarity_min_price_per_delivery_if_trial=Decimal("5.00"),
            tax_rate=Decimal("7.00"),
        )
        price.save()  # full_clean() inside save() must not raise
        assert price.pk is not None

    def test_cannot_subscribe_for_another_member(self, member_user, tenant):
        """A member can only ever subscribe for THEMSELVES — the member is
        taken from the token, and any ``member`` in the body is ignored."""
        me = MemberFactory(user=member_user)
        someone_else = MemberFactory()
        variation, payment_cycle, dsd = self._setup()
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(variation, payment_cycle, dsd, member=str(someone_else.id)),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert Subscription.objects.filter(member=someone_else).count() == 0
        assert Subscription.objects.filter(member=me).count() == 1

    def test_member_cannot_force_trial_or_price(self, member_user, tenant):
        # is_trial is forced False and price comes from the variation's gross
        # price, even if the member tries to inject them.
        from decimal import Decimal

        MemberFactory(user=member_user)
        variation, payment_cycle, dsd = self._setup()
        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                is_trial=True,
                price_per_delivery="0.01",
            ),
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        sub = Subscription.objects.get()
        assert sub.is_trial is False
        # ShareTypeVariationGrossPriceFactory default price_per_delivery.
        assert sub.price_per_delivery == Decimal("10.00")

    @staticmethod
    def _subscription_contract(locale: str = "de") -> ConsentDocument:
        return ConsentDocument.objects.create(
            kind=ConsentKind.SUBSCRIPTION_CONTRACT,
            locale=locale,
            version="v1",
            valid_from=datetime.date(2026, 1, 5),
            body="Abo-Vertrag — Bedingungen …",
        )

    def test_subscription_contract_required_while_one_is_in_force(
        self, member_user, tenant
    ):
        MemberFactory(user=member_user)
        self._subscription_contract(locale="en")  # any locale binds
        variation, payment_cycle, dsd = self._setup()

        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(variation, payment_cycle, dsd),
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "subscription.contract_agreement_required"
        assert Subscription.objects.count() == 0

    def test_accepted_subscription_contract_is_recorded_with_the_subscription(
        self, member_user, tenant
    ):
        member = MemberFactory(user=member_user)
        contract = self._subscription_contract()
        variation, payment_cycle, dsd = self._setup()

        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                subscription_contract_document=str(contract.pk),
            ),
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert Subscription.objects.filter(member=member).count() == 1
        assert ConsentRecord.objects.filter(
            member=member, document=contract, revoked_at__isnull=True
        ).exists()

    def test_a_contract_not_in_force_is_refused(self, member_user, tenant):
        from django.utils import timezone

        MemberFactory(user=member_user)
        self._subscription_contract()
        not_yet_in_force = ConsentDocument.objects.create(
            kind=ConsentKind.SUBSCRIPTION_CONTRACT,
            locale="en",
            version="v2",
            valid_from=timezone.localdate() + datetime.timedelta(days=60),
            body="next version",
        )
        variation, payment_cycle, dsd = self._setup()

        resp = _client_for(member_user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(
                variation,
                payment_cycle,
                dsd,
                subscription_contract_document=str(not_yet_in_force.pk),
            ),
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "subscription.contract_agreement_required"
        assert ConsentRecord.objects.count() == 0

    # ---- Shares waiting for the office's confirmation ----
    LAST_WEEK = datetime.datetime(2026, 4, 1, 12, 0, tzinfo=datetime.UTC)

    def _request_shares(self, user, setup, quantity, **over):
        return _client_for(user).post(
            URL_SUB_SUBSCRIBE,
            self._payload(*setup, quantity=quantity, **over),
            format="json",
        )

    @staticmethod
    def _held(member, dsd, **over) -> Subscription:
        """A draft of five shares, of another size and at another station of
        ``dsd``'s delivery day."""
        fields = {
            "member": member,
            "quantity": 5,
            "default_delivery_station_day": DeliveryStationDayFactory(
                delivery_day=dsd.delivery_day
            ),
            **over,
        }
        return SubscriptionFactory(**fields)

    @staticmethod
    def _assert_too_many(resp, *, awaiting):
        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "subscription.too_many_awaiting_confirmation"
        assert resp.data["field"] == "quantity"
        assert resp.data["details"] == {"limit": 5, "awaiting": awaiting}

    def test_five_shares_in_one_request_are_accepted(self, member_user, tenant):
        member = MemberFactory(user=member_user)

        resp = self._request_shares(member_user, self._setup(), 5)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert Subscription.objects.get(member=member).quantity == 5

    @pytest.mark.parametrize("on_waiting_list", [False, True])
    def test_six_shares_in_one_request_are_refused(
        self, member_user, tenant, on_waiting_list
    ):
        MemberFactory(user=member_user)

        resp = self._request_shares(
            member_user, self._setup(), 6, on_waiting_list=on_waiting_list
        )

        self._assert_too_many(resp, awaiting=0)
        assert Subscription.objects.count() == 0
        assert CapacityReservation.objects.count() == 0

    def test_the_limit_counts_all_open_requests_of_the_member(
        self, member_user, tenant
    ):
        member = MemberFactory(user=member_user)
        setup = self._setup()
        self._held(member, setup[2], quantity=3)

        self._assert_too_many(self._request_shares(member_user, setup, 3), awaiting=3)
        resp = self._request_shares(member_user, setup, 2)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data

    @pytest.mark.parametrize(
        "fields",
        [
            pytest.param({}, id="draft"),
            pytest.param(
                {
                    "on_waiting_list": True,
                    "waiting_list_status": Subscription.WaitingListStatus.PENDING,
                },
                id="on the waiting list",
            ),
            pytest.param(
                {
                    "on_waiting_list": True,
                    "waiting_list_status": (
                        Subscription.WaitingListStatus.SPOT_AVAILABLE
                    ),
                },
                id="offered a place",
            ),
            pytest.param(
                {"waiting_list_status": Subscription.WaitingListStatus.CONFIRMED},
                id="offer accepted",
            ),
        ],
    )
    def test_an_open_request_counts(self, member_user, tenant, fields):
        member = MemberFactory(user=member_user)
        setup = self._setup()
        self._held(member, setup[2], **fields)

        self._assert_too_many(self._request_shares(member_user, setup, 1), awaiting=5)

    @pytest.mark.parametrize(
        "fields",
        [
            pytest.param({"admin_confirmed": True}, id="confirmed"),
            pytest.param({"admin_rejected_at": LAST_WEEK}, id="rejected"),
            pytest.param({"cancelled_at": LAST_WEEK}, id="cancelled"),
            pytest.param(
                {"waiting_list_status": Subscription.WaitingListStatus.DECLINED},
                id="offer declined",
            ),
            pytest.param(
                {"waiting_list_status": Subscription.WaitingListStatus.EXPIRED},
                id="offer expired",
            ),
            pytest.param({"valid_until": datetime.date(2026, 4, 5)}, id="term over"),
        ],
    )
    def test_a_subscription_not_awaiting_confirmation_does_not_count(
        self, member_user, tenant, fields
    ):
        member = MemberFactory(user=member_user)
        setup = self._setup()
        self._held(member, setup[2], **fields)

        resp = self._request_shares(member_user, setup, 5)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data

    def test_a_renewal_draft_does_not_count(self, member_user, tenant):
        member = MemberFactory(user=member_user)
        setup = self._setup()
        ending = self._held(
            member,
            setup[2],
            admin_confirmed=True,
            valid_until=datetime.date(2026, 5, 31),
        )
        self._held(
            member,
            setup[2],
            previous_subscription=ending,
            valid_from=datetime.date(2026, 6, 1),
        )

        resp = self._request_shares(member_user, setup, 5)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data

    def test_a_draft_the_office_entered_does_not_count(self, member_user, tenant):
        member = MemberFactory(user=member_user)
        setup = self._setup()
        self._held(member, setup[2], created_by=JasminUserFactory(roles=["office"]))

        resp = self._request_shares(member_user, setup, 5)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data

    def test_a_draft_the_office_imported_does_not_count(self, member_user, tenant):
        member = MemberFactory(user=member_user)
        setup = self._setup()
        variation, payment_cycle, _ = setup
        header = (
            "member_number,share_type,size,payment_cycle,valid_from,"
            "valid_until,quantity,is_trial"
        )
        row = (
            f"{member.member_number},{variation.share_type.name},{variation.size},"
            f"{payment_cycle.choice},2026-04-06,2026-12-27,5,false"
        )
        result = import_rows_from_csv(
            "subscription",
            "\n".join([header, header, header, row, ""]).encode(),
            importing_user=JasminUserFactory(roles=["office"]),
        )
        assert result.successful == 1, result.errors

        resp = self._request_shares(member_user, setup, 5)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data

    def test_another_members_requests_do_not_count(self, member_user, tenant):
        MemberFactory(user=member_user)
        setup = self._setup()
        self._held(MemberFactory(), setup[2])

        resp = self._request_shares(member_user, setup, 5)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data

    def test_the_office_is_not_limited(self, api_client, user, tenant):
        member = MemberFactory()
        setup = self._setup()
        self._held(member, setup[2])

        resp = api_client.post(
            reverse("abos-list"),
            self._payload(
                *setup,
                quantity=6,
                member=str(member.id),
                is_trial=False,
                price_per_delivery="10.00",
            ),
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert Subscription.objects.get(pk=resp.data["id"]).created_by == user

    def test_the_members_row_is_locked_before_their_requests_are_counted(
        self, member_user, tenant
    ):
        # Two requests sent at once would otherwise each count without the other.
        MemberFactory(user=member_user)
        setup = self._setup()

        with CaptureQueriesContext(connection) as queries:
            resp = self._request_shares(member_user, setup, 1)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        statements = [query["sql"] for query in queries.captured_queries]
        lock = next(
            index
            for index, sql in enumerate(statements)
            if 'FROM "commissioning_member"' in sql and "FOR NO KEY UPDATE" in sql
        )
        count = next(
            index
            for index, sql in enumerate(statements)
            if 'FROM "commissioning_subscription"' in sql and "SUM(" in sql
        )
        assert lock < count


@pytest.mark.django_db
class TestSelfSubscribeRateLimit:
    """A member's own subscription and cooperative-share requests share one
    hourly budget per login."""

    # The hourly rate of the ``self_subscribe`` scope.
    BUDGET = 20

    @pytest.mark.parametrize(
        "view", [MyCoopShareSubscribeView, MySubscriptionSubscribeView]
    )
    def test_both_views_run_under_the_scope(self, view):
        assert view.throttle_scope == "self_subscribe"
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        assert rates["self_subscribe"] == f"{self.BUDGET}/hour"

    def test_the_request_after_the_budget_is_refused(self, member_user, tenant):
        client = _client_for(member_user)
        # Without a member record each request answers 404 and still counts.
        for _ in range(self.BUDGET):
            resp = client.post(URL_SUB_SUBSCRIBE, {}, format="json")
            assert resp.status_code == status.HTTP_404_NOT_FOUND

        resp = client.post(URL_COOP_SUBSCRIBE, {}, format="json")

        assert resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert resp.data["code"] == "throttled"
        assert "Retry-After" in resp.headers

    def test_another_login_keeps_its_own_budget(self, member_user, tenant):
        client = _client_for(member_user)
        for _ in range(self.BUDGET):
            client.post(URL_SUB_SUBSCRIBE, {}, format="json")

        other = _client_for(JasminUserFactory(roles=["member"]))
        resp = other.post(URL_SUB_SUBSCRIBE, {}, format="json")

        assert resp.status_code == status.HTTP_404_NOT_FOUND


# ---------------------------------------------------------------------------
# my_membership/cancel (self-service membership cancellation)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestMyMembershipCancel:
    def test_anonymous_returns_401(self, anon_client, tenant):
        resp = anon_client.post(URL_MEMBERSHIP_CANCEL, {}, format="json")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

    @time_machine.travel(datetime.date(2026, 6, 1), tick=False)
    def test_user_without_member_returns_404(self, member_user, tenant):
        resp = _client_for(member_user).post(
            URL_MEMBERSHIP_CANCEL, {"effective_at": "2026-12-31"}, format="json"
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @time_machine.travel(datetime.date(2026, 6, 1), tick=False)
    def test_self_cancel_without_active_subscriptions(self, member_user, tenant):
        member = MemberFactory(user=member_user, admin_confirmed=True)
        share = CoopShareFactory(
            member=member, paid_at=datetime.datetime(2026, 1, 5, tzinfo=datetime.UTC)
        )
        resp = _client_for(member_user).post(
            URL_MEMBERSHIP_CANCEL,
            {"effective_at": "2026-12-31", "reason": "leaving"},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK, resp.data
        member.refresh_from_db()
        share.refresh_from_db()
        assert member.cancelled_at is not None
        assert member.cancellation_reason == "leaving"
        assert share.cancelled_at is not None
        assert str(share.payback_due_date) == "2026-12-31"

    @time_machine.travel(datetime.date(2026, 6, 1), tick=False)
    def test_self_cancel_blocked_with_active_subscription(self, member_user, tenant):
        member = MemberFactory(user=member_user, admin_confirmed=True)
        SubscriptionFactory(
            member=member,
            admin_confirmed=True,
        )
        resp = _client_for(member_user).post(
            URL_MEMBERSHIP_CANCEL, {"effective_at": "2026-12-31"}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "member.has_active_subscriptions"
        member.refresh_from_db()
        assert member.cancelled_at is None

    def test_self_cancel_requires_effective_at(self, member_user, tenant):
        MemberFactory(user=member_user, admin_confirmed=True)
        resp = _client_for(member_user).post(URL_MEMBERSHIP_CANCEL, {}, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_self_cancel_rejects_past_effective_at(self, member_user, tenant):
        # A member may not backdate their own exit — that would rewrite
        # the GenG Austrittsdatum and shrink the coop-share payback window
        # without office review. Backdating stays office-only.
        member = MemberFactory(user=member_user, admin_confirmed=True)
        CoopShareFactory(member=member)
        resp = _client_for(member_user).post(
            URL_MEMBERSHIP_CANCEL,
            {"effective_at": "2020-01-01"},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "member.cancel.effective_at_in_past"
        member.refresh_from_db()
        assert member.cancelled_at is None

    @time_machine.travel(datetime.date(2026, 6, 1), tick=False)
    def test_self_cancel_already_cancelled_returns_409(self, member_user, tenant):
        from django.utils import timezone

        MemberFactory(
            user=member_user, admin_confirmed=True, cancelled_at=timezone.now()
        )
        resp = _client_for(member_user).post(
            URL_MEMBERSHIP_CANCEL, {"effective_at": "2026-12-31"}, format="json"
        )
        assert resp.status_code == status.HTTP_409_CONFLICT


# ---------------------------------------------------------------------------
# my_customer_data — a refused PATCH writes nothing
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestMyCustomerDataPatchWritesNothingWhenRefused:
    def test_invalid_payload_leaves_the_contact_untouched(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory(city="Munich")
        ResellerFactory(linked_user=customer_user, contact=contact)
        contacts_before = ContactEntity.objects.count()

        resp = _client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={"email": "not-an-email", "city": "Berlin"},
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert ContactEntity.objects.count() == contacts_before
        contact.refresh_from_db()
        assert contact.city == "Munich"

    def test_step_up_refusal_leaves_the_contact_untouched(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory(city="Munich", iban="DE89370400440532013000")
        ResellerFactory(linked_user=customer_user, contact=contact)
        contacts_before = ContactEntity.objects.count()

        resp = _client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={"iban": "DE89370400440532099999", "city": "Berlin"},
            format="json",
        )

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert ContactEntity.objects.count() == contacts_before
        contact.refresh_from_db()
        assert contact.city == "Munich"
        assert contact.iban == "DE89370400440532013000"

    def test_step_up_client_may_change_the_iban(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory(iban="DE89370400440532013000")
        ResellerFactory(linked_user=customer_user, contact=contact)

        resp = _step_up_client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={"iban": "DE02120300000000202051"},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        contact.refresh_from_db()
        assert contact.iban == "DE02120300000000202051"


# ---------------------------------------------------------------------------
# my_customer_data — a ContactEntity shared with a delivery station
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestMyCustomerDataSharedWithADeliveryStation:
    """A reseller that doubles as a pickup point shares ONE ContactEntity with
    the station, so this surface reaches columns naming a physical location
    members are directed to. Station writes are office-only, and the shared row
    must not be a way around that."""

    LOCKED_CODE = "my_data.shared_station_identity_locked"

    def _shared_contact(self, customer_user):
        contact = ContactEntityFactory(
            company_name="Hof Sonnenblume",
            address="Hauptstrasse 1",
            zip_code="4051",
            city="Basel",
            phone="061 000 00 00",
        )
        ResellerFactory(linked_user=customer_user, contact=contact)
        DeliveryStationFactory(contact=contact)
        return contact

    def test_identity_fields_are_refused_while_a_station_shares_the_row(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        contact = self._shared_contact(customer_user)

        resp = _client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={"city": "Zurich", "address": "Anderswo 9"},
            format="json",
        )

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == self.LOCKED_CODE
        contact.refresh_from_db()
        assert contact.city == "Basel"
        assert contact.address == "Hauptstrasse 1"

    def test_personal_contact_fields_on_the_same_row_stay_editable(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        contact = self._shared_contact(customer_user)

        resp = _client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={"phone": "061 111 11 11"},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        contact.refresh_from_db()
        assert contact.phone == "061 111 11 11"

    def test_echoing_an_unchanged_identity_field_is_not_a_refusal(self, tenant):
        """The guard compares against the stored row, not the mere presence of
        the key — a form that resubmits every field must still save."""
        customer_user = JasminUserFactory(roles=["customer"])
        contact = self._shared_contact(customer_user)

        resp = _client_for(customer_user).patch(
            URL_MY_CUSTOMER,
            data={"city": "Basel", "phone": "061 222 22 22"},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        contact.refresh_from_db()
        assert contact.phone == "061 222 22 22"

    def test_a_customer_whose_contact_backs_no_station_edits_freely(self, tenant):
        customer_user = JasminUserFactory(roles=["customer"])
        contact = ContactEntityFactory(city="Basel")
        ResellerFactory(linked_user=customer_user, contact=contact)

        resp = _client_for(customer_user).patch(
            URL_MY_CUSTOMER, data={"city": "Zurich"}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        contact.refresh_from_db()
        assert contact.city == "Zurich"
