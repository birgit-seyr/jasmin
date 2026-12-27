"""Tests for the additional-share ("Zusatz") base-coverage guard."""

from __future__ import annotations

import datetime

import pytest
import time_machine

from apps.commissioning.errors import (
    AdditionalShareBaseNotConfirmed,
    AdditionalShareExceedsBase,
    AdditionalShareRequiresBase,
    ShareTypeAdditionalFlagLocked,
)
from apps.commissioning.models import ShareDelivery, Subscription
from apps.commissioning.services.additional_share_policy import (
    assert_additional_share_has_base,
)
from apps.commissioning.services.subscription_service import SubscriptionService
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    JasminUserFactory,
    MemberFactory,
    PaymentCycleFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)

# Base subscription term (factory defaults: Monday valid_from, Sunday valid_until).
_BASE_FROM = datetime.date(2026, 1, 5)
_BASE_UNTIL = datetime.date(2027, 1, 3)


def _base_variation(size="M"):
    return ShareTypeVariationFactory(
        share_type=ShareTypeFactory(
            share_option="HARVEST_SHARE", is_additional_share_type=False
        ),
        size=size,
    )


def _addon_variation(size="M"):
    return ShareTypeVariationFactory(
        share_type=ShareTypeFactory(
            share_option="HONEY_SHARE", is_additional_share_type=True
        ),
        size=size,
    )


def _base_subscription(member):
    return SubscriptionFactory(
        member=member,
        share_type_variation=_base_variation(),
        valid_from=_BASE_FROM,
        valid_until=_BASE_UNTIL,
    )


@pytest.mark.django_db
class TestAdditionalShareGuard:
    def test_base_share_is_always_allowed(self, tenant):
        member = MemberFactory()
        base_var = _base_variation()
        # A non-additional variation never needs a base — no raise even with no
        # existing subscriptions.
        assert_additional_share_has_base(
            member_id=member.id,
            share_type_variation_id=base_var.id,
            valid_from=_BASE_FROM,
            valid_until=_BASE_UNTIL,
        )

    def test_additional_without_base_raises(self, tenant):
        member = MemberFactory()
        addon_var = _addon_variation()
        with pytest.raises(AdditionalShareRequiresBase):
            assert_additional_share_has_base(
                member_id=member.id,
                share_type_variation_id=addon_var.id,
                valid_from=datetime.date(2026, 2, 2),
                valid_until=datetime.date(2026, 6, 28),
            )

    def test_additional_within_base_is_allowed(self, tenant):
        member = MemberFactory()
        _base_subscription(member)
        addon_var = _addon_variation()
        # Fully inside the base term → allowed.
        assert_additional_share_has_base(
            member_id=member.id,
            share_type_variation_id=addon_var.id,
            valid_from=datetime.date(2026, 2, 2),
            valid_until=datetime.date(2026, 12, 27),
        )

    def test_additional_exceeding_base_raises_with_suggestion(self, tenant):
        member = MemberFactory()
        _base_subscription(member)
        addon_var = _addon_variation()
        with pytest.raises(AdditionalShareExceedsBase) as exc:
            assert_additional_share_has_base(
                member_id=member.id,
                share_type_variation_id=addon_var.id,
                valid_from=datetime.date(2026, 2, 2),
                valid_until=datetime.date(2027, 6, 27),  # past the base's end
            )
        assert exc.value.details["suggested_valid_until"] == str(_BASE_UNTIL)

    def test_base_starting_after_addon_does_not_cover_start(self, tenant):
        member = MemberFactory()
        _base_subscription(member)  # base starts 2026-01-05
        addon_var = _addon_variation()
        # Add-on starts BEFORE the base → no base active at its start.
        with pytest.raises(AdditionalShareRequiresBase):
            assert_additional_share_has_base(
                member_id=member.id,
                share_type_variation_id=addon_var.id,
                valid_from=datetime.date(2025, 12, 1),
                valid_until=datetime.date(2026, 6, 28),
            )

    def test_cancelled_base_effective_end_is_used(self, tenant):
        member = MemberFactory()
        base = _base_subscription(member)
        # Cancellation leaves valid_until intact but caps the effective end.
        cancelled_end = datetime.date(2026, 6, 28)
        Subscription.objects.filter(pk=base.pk).update(
            cancelled_effective_at=cancelled_end
        )
        addon_var = _addon_variation()
        with pytest.raises(AdditionalShareExceedsBase) as exc:
            assert_additional_share_has_base(
                member_id=member.id,
                share_type_variation_id=addon_var.id,
                valid_from=datetime.date(2026, 2, 2),
                valid_until=datetime.date(2026, 12, 27),
            )
        assert exc.value.details["suggested_valid_until"] == str(cancelled_end)

    def test_a_base_and_its_renewal_cover_together(self, tenant):
        member = MemberFactory()
        base = _base_subscription(member)
        SubscriptionFactory(
            member=member,
            share_type_variation=base.share_type_variation,
            default_delivery_station_day=base.default_delivery_station_day,
            valid_from=_BASE_UNTIL + datetime.timedelta(days=1),
            valid_until=datetime.date(2028, 1, 2),
        )
        assert_additional_share_has_base(
            member_id=member.id,
            share_type_variation_id=_addon_variation().id,
            valid_from=datetime.date(2026, 6, 1),
            valid_until=datetime.date(2027, 6, 27),
        )

    def test_a_gap_between_bases_ends_the_coverage(self, tenant):
        member = MemberFactory()
        base = _base_subscription(member)
        SubscriptionFactory(
            member=member,
            share_type_variation=base.share_type_variation,
            default_delivery_station_day=base.default_delivery_station_day,
            valid_from=datetime.date(2027, 1, 11),
            valid_until=datetime.date(2028, 1, 2),
        )
        with pytest.raises(AdditionalShareExceedsBase) as exc:
            assert_additional_share_has_base(
                member_id=member.id,
                share_type_variation_id=_addon_variation().id,
                valid_from=datetime.date(2026, 6, 1),
                valid_until=datetime.date(2027, 6, 27),
            )
        assert exc.value.details["suggested_valid_until"] == str(_BASE_UNTIL)

    def test_create_bare_subscription_enforces_the_guard(self, tenant):
        member = MemberFactory()
        addon_var = _addon_variation()
        # No base for this member → the create path refuses the add-on before
        # any row / capacity work happens.
        with pytest.raises(AdditionalShareRequiresBase):
            SubscriptionService().create_bare_subscription(
                {
                    "member": member.id,
                    "share_type_variation": addon_var.id,
                    "valid_from": datetime.date(2026, 2, 2),
                    "valid_until": datetime.date(2026, 6, 28),
                    "default_delivery_station_day": DeliveryStationDayFactory(),
                    "quantity": 1,
                }
            )
        assert not Subscription.objects.filter(member=member).exists()


# Today is a Monday, so the first Sunday a cancellation can take is 2026-04-05;
# the terms below start the week after.
_FROZEN_TODAY = datetime.date(2026, 3, 30)
_TERM_FROM = datetime.date(2026, 4, 6)
_TERM_UNTIL = datetime.date(2026, 5, 31)


@pytest.fixture
def station_day(tenant):
    return DeliveryStationDayFactory(
        delivery_day=SharesDeliveryDayFactory(day_number=2)
    )


def _draft(member, variation, station_day, valid_from=_TERM_FROM):
    return SubscriptionService().create_bare_subscription(
        {
            "member": member.pk,
            "share_type_variation": variation.pk,
            "valid_from": valid_from,
            "valid_until": _TERM_UNTIL,
            "quantity": 1,
            "payment_cycle": PaymentCycleFactory(),
            "default_delivery_station_day": station_day,
        }
    )


def _confirmed(member, variation, station_day, valid_from=_TERM_FROM):
    subscription = _draft(member, variation, station_day, valid_from)
    subscription.confirm(admin_user=JasminUserFactory(), save=True)
    return subscription


@pytest.mark.django_db
class TestConfirmNeedsAConfirmedBase:
    @pytest.fixture(autouse=True)
    def _frozen_today(self):
        with time_machine.travel(_FROZEN_TODAY, tick=False):
            yield

    def test_an_additional_share_on_a_draft_base_is_not_confirmed(self, station_day):
        member = MemberFactory()
        _draft(member, _base_variation(), station_day)
        additional = _draft(member, _addon_variation(), station_day)
        with pytest.raises(AdditionalShareBaseNotConfirmed):
            additional.confirm(admin_user=JasminUserFactory(), save=True)
        additional.refresh_from_db()
        assert not additional.admin_confirmed

    def test_it_is_confirmed_once_the_base_is(self, station_day):
        member = MemberFactory()
        base = _draft(member, _base_variation(), station_day)
        additional = _draft(member, _addon_variation(), station_day)
        base.confirm(admin_user=JasminUserFactory(), save=True)
        additional.confirm(admin_user=JasminUserFactory(), save=True)
        additional.refresh_from_db()
        assert additional.admin_confirmed


@pytest.mark.django_db
class TestCancellingABaseEndsItsAdditionalShares:
    @pytest.fixture(autouse=True)
    def _frozen_today(self):
        with time_machine.travel(_FROZEN_TODAY, tick=False):
            yield

    def test_a_running_additional_share_ends_with_the_base(self, station_day):
        member = MemberFactory()
        base = _confirmed(member, _base_variation(), station_day)
        additional = _confirmed(member, _addon_variation(), station_day)
        effective_at = datetime.date(2026, 4, 12)
        SubscriptionService().cancel_subscription(
            base, cancelled_by=JasminUserFactory(), effective_at=effective_at
        )
        additional.refresh_from_db()
        assert additional.cancelled_effective_at == effective_at
        assert additional.valid_until == effective_at
        # Only Wednesday 2026-04-08 lies before the end.
        assert ShareDelivery.objects.filter(subscription=additional).count() == 1

    def test_one_under_notice_to_a_later_date_ends_with_the_base_too(self, station_day):
        member = MemberFactory()
        base = _confirmed(member, _base_variation(), station_day)
        additional = _confirmed(member, _addon_variation(), station_day)
        service = SubscriptionService()
        service.cancel_subscription(
            additional,
            cancelled_by=JasminUserFactory(),
            effective_at=datetime.date(2026, 5, 17),
        )
        effective_at = datetime.date(2026, 4, 12)

        service.cancel_subscription(
            base, cancelled_by=JasminUserFactory(), effective_at=effective_at
        )

        additional.refresh_from_db()
        assert additional.cancelled_effective_at == effective_at
        assert ShareDelivery.objects.filter(subscription=additional).count() == 1

    def test_one_under_notice_to_an_earlier_date_keeps_its_end(self, station_day):
        member = MemberFactory()
        base = _confirmed(member, _base_variation(), station_day)
        additional = _confirmed(member, _addon_variation(), station_day)
        service = SubscriptionService()
        service.cancel_subscription(
            additional,
            cancelled_by=JasminUserFactory(),
            effective_at=datetime.date(2026, 4, 12),
        )

        service.cancel_subscription(
            base,
            cancelled_by=JasminUserFactory(),
            effective_at=datetime.date(2026, 5, 17),
        )

        additional.refresh_from_db()
        assert additional.cancelled_effective_at == datetime.date(2026, 4, 12)

    def test_one_starting_after_the_base_ends_never_starts(self, station_day):
        member = MemberFactory()
        base = _confirmed(member, _base_variation(), station_day)
        additional = _confirmed(
            member,
            _addon_variation(),
            station_day,
            valid_from=datetime.date(2026, 5, 4),
        )
        SubscriptionService().cancel_subscription(
            base,
            cancelled_by=JasminUserFactory(),
            effective_at=datetime.date(2026, 4, 12),
        )
        additional.refresh_from_db()
        assert additional.cancelled_at is not None
        assert additional.cancelled_effective_at == datetime.date(2026, 5, 3)
        assert not ShareDelivery.objects.filter(subscription=additional).exists()

    def test_another_base_keeps_it_running(self, station_day):
        member = MemberFactory()
        base = _confirmed(member, _base_variation(), station_day)
        _confirmed(member, _base_variation(size="L"), station_day)
        additional = _confirmed(member, _addon_variation(), station_day)
        SubscriptionService().cancel_subscription(
            base,
            cancelled_by=JasminUserFactory(),
            effective_at=datetime.date(2026, 4, 12),
        )
        additional.refresh_from_db()
        assert additional.cancelled_at is None

    def test_a_share_without_a_confirmed_base_on_its_start_keeps_its_past(
        self, station_day
    ):
        """An additional share confirmed on a draft base, then covered by a base
        starting a week later, keeps the weeks already packed."""
        member = MemberFactory()
        draft_base = _confirmed(member, _base_variation(), station_day)
        later_base = _confirmed(
            member,
            _base_variation(size="L"),
            station_day,
            valid_from=datetime.date(2026, 4, 13),
        )
        additional = _confirmed(member, _addon_variation(), station_day)
        Subscription.objects.filter(pk=draft_base.pk).update(admin_confirmed=False)
        with time_machine.travel(datetime.date(2026, 4, 20), tick=False):
            SubscriptionService().cancel_subscription(
                later_base,
                cancelled_by=JasminUserFactory(),
                effective_at=datetime.date(2026, 4, 26),
            )
        additional.refresh_from_db()
        assert additional.cancelled_effective_at == datetime.date(2026, 4, 26)
        # Wednesdays 04-08, 04-15 and 04-22.
        assert ShareDelivery.objects.filter(subscription=additional).count() == 3

    def test_a_coverage_gap_in_the_past_does_not_block_the_cancel(self, station_day):
        member = MemberFactory()
        ended_base = _confirmed(member, _base_variation(), station_day)
        later_base = _confirmed(
            member,
            _base_variation(size="L"),
            station_day,
            valid_from=datetime.date(2026, 4, 20),
        )
        additional = _confirmed(member, _addon_variation(), station_day)
        Subscription.objects.filter(pk=ended_base.pk).update(
            valid_until=datetime.date(2026, 4, 12)
        )
        with time_machine.travel(datetime.date(2026, 4, 20), tick=False):
            SubscriptionService().cancel_subscription(
                later_base,
                cancelled_by=JasminUserFactory(),
                effective_at=datetime.date(2026, 4, 26),
            )
        additional.refresh_from_db()
        assert additional.cancelled_effective_at == datetime.date(2026, 4, 26)

    def test_cancelling_an_additional_share_leaves_the_base(self, station_day):
        member = MemberFactory()
        base = _confirmed(member, _base_variation(), station_day)
        additional = _confirmed(member, _addon_variation(), station_day)
        SubscriptionService().cancel_subscription(
            additional,
            cancelled_by=JasminUserFactory(),
            effective_at=datetime.date(2026, 4, 12),
        )
        base.refresh_from_db()
        assert base.cancelled_at is None


@pytest.mark.django_db
class TestTheAdditionalFlagStaysPut:
    def test_a_subscribed_share_type_keeps_its_flag(self, tenant):
        member = MemberFactory()
        base = _base_subscription(member)
        share_type = base.share_type_variation.share_type
        share_type.is_additional_share_type = True
        with pytest.raises(ShareTypeAdditionalFlagLocked):
            share_type.save()

    def test_an_unsubscribed_share_type_may_flip(self, tenant):
        share_type = _base_variation().share_type
        share_type.is_additional_share_type = True
        share_type.save()
        share_type.refresh_from_db()
        assert share_type.is_additional_share_type

    def test_a_subscribed_size_stays_on_its_side(self, tenant):
        member = MemberFactory()
        base = _base_subscription(member)
        variation = base.share_type_variation
        variation.share_type = _addon_variation(size="L").share_type
        with pytest.raises(ShareTypeAdditionalFlagLocked):
            variation.save()
