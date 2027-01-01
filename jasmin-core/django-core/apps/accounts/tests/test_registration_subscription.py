"""The subscription an applicant picks in the registration wizard."""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.models import JasminUser
from apps.accounts.services.registration_service import (
    RegistrationError,
    register_public_applicant,
)
from apps.commissioning.errors import (
    DeliveryStationOverCapacity,
    SubscriptionEndBeyondTerm,
    SubscriptionStationInactive,
    TooManySharesAwaitingConfirmation,
    TrialNotAllowedForShareSize,
)
from apps.commissioning.models import (
    CapacityReservation,
    ConsentDocument,
    ConsentRecord,
    DeliveryStation,
    Member,
    Subscription,
)
from apps.commissioning.models.choices import ConsentKind
from apps.commissioning.services.member_service import MemberService
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    JasminUserFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)
from apps.commissioning.tests.factories.members import PaymentCycleFactory
from apps.commissioning.tests.factories.shares import (
    ShareTypeVariationGrossPriceFactory,
)
from apps.shared.tenants.models import TenantSettings

# A one-week term well after the suite's day (2026-04-06).
VALID_FROM = datetime.date(2026, 9, 7)
VALID_UNTIL = datetime.date(2026, 9, 13)

APPLICANT = {
    "first_name": "Selma",
    "last_name": "Selfreg",
    "email": "selma@example.com",
    "user_language": "en",
}


@pytest.fixture(autouse=True)
def _email_verified():
    with patch(
        "apps.accounts.services.email_verification_service.is_email_verified",
        return_value=True,
    ):
        yield


def _variation(**fields):
    variation = ShareTypeVariationFactory(
        share_type=ShareTypeFactory(share_option="HARVEST_SHARE"), **fields
    )
    ShareTypeVariationGrossPriceFactory(
        share_type_variation=variation,
        price_per_delivery=Decimal("10.00"),
        price_per_delivery_if_trial=Decimal("6.00"),
    )
    return variation


def _station_day(capacity=5):
    return DeliveryStationDayFactory(
        delivery_day=SharesDeliveryDayFactory(), capacity=capacity
    )


def _choice(variation, station_day, **over):
    return {
        **APPLICANT,
        "share_type_variation_id": str(variation.id),
        "quantity": 2,
        "default_delivery_station_day": str(station_day.id),
        "payment_cycle": str(PaymentCycleFactory().id),
        "valid_from": VALID_FROM.isoformat(),
        "valid_until": VALID_UNTIL.isoformat(),
        **over,
    }


def _fill(station_day):
    """Take the one place of ``station_day`` in the term's week."""
    occupier = SubscriptionFactory(
        share_type_variation=_variation(),
        default_delivery_station_day=station_day,
        valid_from=VALID_FROM,
        valid_until=VALID_UNTIL,
    )
    year, week, _ = VALID_FROM.isocalendar()
    CapacityReservation.objects.create(
        subscription=occupier,
        delivery_station_day=station_day,
        year=year,
        week=week,
        expires_at=timezone.now() + datetime.timedelta(days=1),
    )


def _waiting_list(tenant, *, allowed):
    TenantSettings.objects.create(
        tenant=tenant,
        valid_from=timezone.now() - datetime.timedelta(seconds=1),
        allows_waiting_list_for_subscriptions=allowed,
    )


@pytest.mark.django_db
class TestRegistrationSubscription:
    def test_the_choice_becomes_a_draft_that_holds_its_place(self, tenant):
        variation, station_day = _variation(), _station_day(capacity=5)
        result = register_public_applicant(
            data=_choice(variation, station_day, message="See you soon"),
            tenant=tenant,
        )

        member = Member.objects.get(id=result["member_id"])
        subscription = Subscription.objects.get(member=member)
        assert subscription.share_type_variation_id == variation.id
        assert subscription.default_delivery_station_day_id == station_day.id
        assert subscription.quantity == 2
        assert (subscription.valid_from, subscription.valid_until) == (
            VALID_FROM,
            VALID_UNTIL,
        )
        assert subscription.price_per_delivery == Decimal("10.00")
        assert subscription.admin_confirmed is False
        assert subscription.is_trial is False
        assert subscription.on_waiting_list is False
        assert CapacityReservation.objects.filter(subscription=subscription).exists()
        assert result["subscription_on_waiting_list"] is False
        # The note is the applicant's own message, nothing else.
        assert member.note == "See you soon"

    def test_no_choice_creates_no_subscription(self, tenant):
        result = register_public_applicant(
            data={**APPLICANT, "quantity": 2}, tenant=tenant
        )

        member = Member.objects.get(id=result["member_id"])
        assert not Subscription.objects.filter(member=member).exists()
        assert member.note is None
        assert result["subscription_on_waiting_list"] is False

    def test_a_requested_price_is_ignored_without_solidarity_pricing(self, tenant):
        result = register_public_applicant(
            data=_choice(_variation(), _station_day(), price_per_delivery="0.01"),
            tenant=tenant,
        )

        subscription = Subscription.objects.get(member_id=result["member_id"])
        assert subscription.price_per_delivery == Decimal("10.00")

    def test_a_trial_registration_gets_a_trial_at_the_trial_price(self, tenant):
        variation = _variation(allowed_for_trial_subscription=True)
        result = register_public_applicant(
            data=_choice(variation, _station_day(), is_trial=True), tenant=tenant
        )

        subscription = Subscription.objects.get(member_id=result["member_id"])
        assert subscription.is_trial is True
        assert subscription.price_per_delivery == Decimal("6.00")

    def test_a_size_closed_to_trials_refuses_the_trial_registration(self, tenant):
        with pytest.raises(TrialNotAllowedForShareSize):
            register_public_applicant(
                data=_choice(_variation(), _station_day(), is_trial=True),
                tenant=tenant,
            )

        assert not JasminUser.objects.filter(email=APPLICANT["email"]).exists()
        assert not Member.objects.filter(email=APPLICANT["email"]).exists()

    @pytest.mark.parametrize(
        ("delivery_cycle", "weeks"), [("WEEKLY", 2), ("EVEN_WEEKS", 4)]
    )
    def test_a_trial_runs_for_the_tenants_number_of_deliveries_at_most(
        self, tenant, delivery_cycle, weeks
    ):
        TenantSettings.objects.create(
            tenant=tenant,
            valid_from=timezone.now() - datetime.timedelta(seconds=1),
            allowed_trial_subscription_duration=2,
        )
        variation = _variation(allowed_for_trial_subscription=True)
        variation.share_type.delivery_cycle = delivery_cycle
        variation.share_type.save()
        station_day = _station_day()
        last_day = VALID_FROM + datetime.timedelta(weeks=weeks, days=-1)

        def register(valid_until, email):
            return register_public_applicant(
                data=_choice(
                    variation,
                    station_day,
                    is_trial=True,
                    valid_until=valid_until.isoformat(),
                    email=email,
                ),
                tenant=tenant,
            )

        with pytest.raises(SubscriptionEndBeyondTerm):
            register(last_day + datetime.timedelta(weeks=1), "late@example.com")
        assert not Member.objects.filter(email="late@example.com").exists()

        result = register(last_day, "intime@example.com")
        subscription = Subscription.objects.get(member_id=result["member_id"])
        assert subscription.valid_until == last_day

    def test_a_full_station_day_puts_the_draft_on_the_waiting_list(self, tenant):
        station_day = _station_day(capacity=1)
        _fill(station_day)
        result = register_public_applicant(
            data=_choice(_variation(), station_day, quantity=1), tenant=tenant
        )

        subscription = Subscription.objects.get(member_id=result["member_id"])
        assert subscription.on_waiting_list is True
        assert (
            subscription.waiting_list_status == Subscription.WaitingListStatus.PENDING
        )
        assert not CapacityReservation.objects.filter(
            subscription=subscription
        ).exists()
        assert result["subscription_on_waiting_list"] is True

    def test_five_shares_register(self, tenant):
        result = register_public_applicant(
            data=_choice(_variation(), _station_day(), quantity=5), tenant=tenant
        )

        subscription = Subscription.objects.get(member_id=result["member_id"])
        assert subscription.quantity == 5
        assert subscription.on_waiting_list is False

    def test_more_than_five_shares_refuse_the_registration(self, tenant):
        with pytest.raises(TooManySharesAwaitingConfirmation) as refusal:
            register_public_applicant(
                data=_choice(_variation(), _station_day(capacity=50), quantity=6),
                tenant=tenant,
            )

        assert refusal.value.field == "quantity"
        assert refusal.value.details == {"limit": 5, "awaiting": 0}
        assert not JasminUser.objects.filter(email=APPLICANT["email"]).exists()
        assert not Member.objects.filter(email=APPLICANT["email"]).exists()
        assert not Subscription.objects.exists()

    def test_five_shares_at_a_full_station_day_join_the_waiting_list(self, tenant):
        # The second attempt, onto the list, isn't counted on top of the first.
        station_day = _station_day(capacity=1)
        _fill(station_day)
        result = register_public_applicant(
            data=_choice(_variation(), station_day, quantity=5), tenant=tenant
        )

        subscription = Subscription.objects.get(member_id=result["member_id"])
        assert subscription.quantity == 5
        assert subscription.on_waiting_list is True

    def test_a_full_station_day_refuses_the_registration_without_a_waiting_list(
        self, tenant
    ):
        _waiting_list(tenant, allowed=False)
        station_day = _station_day(capacity=1)
        _fill(station_day)

        with pytest.raises(DeliveryStationOverCapacity):
            register_public_applicant(
                data=_choice(_variation(), station_day, quantity=1), tenant=tenant
            )

        assert not JasminUser.objects.filter(email=APPLICANT["email"]).exists()
        assert not Member.objects.filter(email=APPLICANT["email"]).exists()

    def test_an_inactive_station_refuses_the_registration(self, tenant):
        station_day = _station_day()
        DeliveryStation.objects.filter(pk=station_day.delivery_station_id).update(
            is_active=False
        )

        with pytest.raises(SubscriptionStationInactive):
            register_public_applicant(
                data=_choice(_variation(), station_day), tenant=tenant
            )

        assert not JasminUser.objects.filter(email=APPLICANT["email"]).exists()
        assert not Member.objects.filter(email=APPLICANT["email"]).exists()

    def test_a_choice_without_its_station_day_is_refused_before_anything_is_created(
        self, tenant
    ):
        choice = _choice(_variation(), _station_day())
        del choice["default_delivery_station_day"]

        with pytest.raises(ValidationError) as refusal:
            register_public_applicant(data=choice, tenant=tenant)

        assert "default_delivery_station_day" in refusal.value.detail
        assert not JasminUser.objects.filter(email=APPLICANT["email"]).exists()

    def test_the_choice_needs_the_subscription_contract_while_one_is_in_force(
        self, tenant
    ):
        contract = ConsentDocument.objects.create(
            kind=ConsentKind.SUBSCRIPTION_CONTRACT,
            locale="de",
            version="v1",
            valid_from=datetime.date(2026, 1, 5),
            body="Abo-Vertrag",
        )
        choice = _choice(_variation(), _station_day())

        with pytest.raises(RegistrationError) as refusal:
            register_public_applicant(data=choice, tenant=tenant)
        assert refusal.value.field == "accepted_consent_documents"
        assert not JasminUser.objects.filter(email=APPLICANT["email"]).exists()

        result = register_public_applicant(
            data={
                **choice,
                "accepted_consent_documents": {
                    ConsentKind.SUBSCRIPTION_CONTRACT: contract.id
                },
            },
            tenant=tenant,
        )
        member = Member.objects.get(id=result["member_id"])
        assert ConsentRecord.objects.filter(member=member, document=contract).exists()
        assert Subscription.objects.filter(member=member).exists()

    def test_rejecting_the_applicant_rejects_the_draft_and_frees_its_place(
        self, tenant
    ):
        result = register_public_applicant(
            data=_choice(_variation(), _station_day(capacity=5)), tenant=tenant
        )
        member = Member.objects.get(id=result["member_id"])

        MemberService().reject_and_notify(
            member, admin_user=JasminUserFactory(), reason="No place this year"
        )

        subscription = Subscription.objects.get(member=member)
        assert subscription.admin_rejected_at is not None
        assert not CapacityReservation.objects.filter(
            subscription=subscription
        ).exists()
