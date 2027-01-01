"""Tests for the farm-wide ShareTypeVariation production cap.

The production-axis twin of the delivery-station-day capacity (that one is
tested in ``test_capacity_reservation.py``).
"""

from __future__ import annotations

import datetime

import pytest
import time_machine
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from apps.commissioning.errors import ShareTypeVariationOverCapacity
from apps.commissioning.models import Subscription
from apps.commissioning.serializers.share_sizes_serializer import (
    SHARE_SIZE_INTERNAL_FIELDS,
)
from apps.commissioning.serializers.shares_serializer import (
    ShareTypeVariationSerializer,
)
from apps.commissioning.services.subscription_service import SubscriptionService
from apps.commissioning.services.variation_capacity_service import (
    VariationCapacityService,
)
from apps.commissioning.tests.factories import (
    DeliveryExceptionPeriodFactory,
    DeliveryStationDayFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)

# A term that covers the frozen instant below, so live subs are counted.
# Subscriptions require a Monday valid_from + a Sunday valid_until.
_SPAN = {
    "valid_from": datetime.date(2026, 1, 5),  # Monday
    "valid_until": datetime.date(2027, 1, 3),  # Sunday
}

# The instant the whole module runs at. ``_SPAN`` brackets it, so a subscription
# built from it reads as live no matter how far the real clock has moved on.
_NOW = datetime.datetime(2026, 7, 20, 12, 0)


@pytest.fixture(autouse=True)
def _frozen_clock():
    with time_machine.travel(_NOW, tick=False):
        yield


@pytest.fixture
def dsd():
    # One shared, capacity-less delivery-station-day for a test's subscriptions:
    # each SubscriptionFactory would otherwise spawn its own DSD (+ open
    # SharesDeliveryDay) and trip the "one open per day" constraint. Variation
    # capacity is independent of the DSD, so a single shared one is fine.
    return DeliveryStationDayFactory()


def _confirmed(variation, dsd, quantity=1, **extra):
    span = {
        **_SPAN,
        **{k: extra.pop(k) for k in ("valid_from", "valid_until") if k in extra},
    }
    extra.setdefault("admin_confirmed", True)
    return SubscriptionFactory(
        share_type_variation=variation,
        default_delivery_station_day=dsd,
        quantity=quantity,
        **span,
        **extra,
    )


@pytest.mark.django_db
class TestVariationCapacity:
    def test_assert_raises_when_new_sub_would_exceed(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=3)
        _confirmed(variation, dsd, quantity=3)
        new = _confirmed(variation, dsd, quantity=1)
        with pytest.raises(ShareTypeVariationOverCapacity):
            VariationCapacityService.assert_capacity_available(new)

    def test_assert_passes_under_cap(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=5)
        _confirmed(variation, dsd, quantity=2)
        new = _confirmed(variation, dsd, quantity=1)
        VariationCapacityService.assert_capacity_available(new)  # no raise

    def test_ample_capacity_never_blocks(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=1000)
        _confirmed(variation, dsd, quantity=99)
        new = _confirmed(variation, dsd, quantity=99)
        VariationCapacityService.assert_capacity_available(new)  # no raise

    def test_non_overlapping_terms_do_not_count(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=1)
        # An existing sub whose term ends BEFORE the new one begins — no overlap
        # (both within the variation's open window from 2026-01-05).
        _confirmed(
            variation,
            dsd,
            quantity=1,
            valid_from=datetime.date(2026, 1, 5),  # Monday
            valid_until=datetime.date(2026, 6, 28),  # Sunday
        )
        new = _confirmed(
            variation,
            dsd,
            quantity=1,
            valid_from=datetime.date(2026, 7, 6),  # Monday, after the above ends
            valid_until=datetime.date(2027, 1, 3),  # Sunday
        )
        VariationCapacityService.assert_capacity_available(new)  # no raise

    def test_peak_week_counts_concurrency_not_total_overlap(self, tenant, dsd):
        # Two existing subs each overlap the new sub's term but NOT each other
        # (sequential halves). Concurrent occupancy is therefore only 1 in any
        # single week — a "sum every overlapping sub" model would count 2 and
        # wrongly block. Peak-week must let this through.
        variation = ShareTypeVariationFactory(capacity=2)
        _confirmed(
            variation,
            dsd,
            quantity=1,
            valid_from=datetime.date(2026, 1, 5),  # Monday
            valid_until=datetime.date(2026, 6, 28),  # Sunday
        )
        _confirmed(
            variation,
            dsd,
            quantity=1,
            valid_from=datetime.date(2026, 7, 6),  # Monday, after the first ends
            valid_until=datetime.date(2027, 1, 3),  # Sunday
        )
        new = _confirmed(variation, dsd, quantity=1)  # spans the whole year
        VariationCapacityService.assert_capacity_available(new)  # no raise

    def test_peak_week_blocks_when_subs_are_concurrent(self, tenant, dsd):
        # Same cap=2, but now both existing subs run the FULL term → concurrent
        # occupancy is 2 every week, so the peak week is full.
        variation = ShareTypeVariationFactory(capacity=2)
        _confirmed(variation, dsd, quantity=1)
        _confirmed(variation, dsd, quantity=1)
        new = _confirmed(variation, dsd, quantity=1)
        with pytest.raises(ShareTypeVariationOverCapacity):
            VariationCapacityService.assert_capacity_available(new)

    def test_a_term_inside_a_pause_occupies_nothing(self, tenant, dsd):
        # The existing term's every week is paused (Lieferpause), so it delivers
        # nothing and leaves the one slot free for the whole-year term.
        variation = ShareTypeVariationFactory(capacity=1)
        DeliveryExceptionPeriodFactory(
            share_type_variation=variation,
            valid_from=datetime.date(2026, 8, 3),  # Monday
            valid_until=datetime.date(2026, 8, 16),  # Sunday
        )
        _confirmed(
            variation,
            dsd,
            quantity=1,
            valid_from=datetime.date(2026, 8, 3),
            valid_until=datetime.date(2026, 8, 16),
        )
        new = _confirmed(variation, dsd, quantity=1)

        VariationCapacityService.assert_capacity_available(new)  # no raise
        # The capacity-edit floor counts the whole-year term alone.
        assert (
            VariationCapacityService.peak_occupied_from_week(
                variation_id=variation.pk, from_date=datetime.date(2026, 7, 20)
            )
            == 1
        )

    def test_a_term_that_outlasts_a_pause_counts_after_it(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=1)
        DeliveryExceptionPeriodFactory(
            share_type_variation=variation,
            valid_from=datetime.date(2026, 8, 3),  # Monday
            valid_until=datetime.date(2026, 8, 16),  # Sunday
        )
        _confirmed(
            variation,
            dsd,
            quantity=1,
            valid_from=datetime.date(2026, 8, 3),
            valid_until=datetime.date(2026, 8, 30),  # two weeks past the pause
        )
        new = _confirmed(variation, dsd, quantity=1)

        with pytest.raises(ShareTypeVariationOverCapacity):
            VariationCapacityService.assert_capacity_available(new)

    @time_machine.travel(datetime.datetime(2026, 7, 20, 12, 0), tick=False)
    def test_fully_past_occupancy_does_not_block_historical_confirm(self, tenant, dsd):
        # Only current/future weeks materialise, so the
        # production cap must ignore a PAST-only occupant when confirming a
        # back-dated onboarding import. Frozen on a Monday so "now" is fixed:
        # cap=1 filled solely in weeks before this Monday still leaves the
        # current+future weeks open, so a back-dated term reaching into the
        # future fits. Without the clamp the past occupant would overlap the
        # historical valid_from and wrongly block the confirm.
        variation = ShareTypeVariationFactory(capacity=1)
        _confirmed(
            variation,
            dsd,
            quantity=1,
            valid_from=datetime.date(2026, 1, 5),  # Monday
            valid_until=datetime.date(2026, 6, 28),  # Sunday — before "now"
        )
        new = _confirmed(
            variation,
            dsd,
            quantity=1,
            valid_from=datetime.date(2026, 1, 5),  # Monday, historical
            valid_until=datetime.date(2027, 1, 3),  # Sunday, future
        )
        VariationCapacityService.assert_capacity_available(new)  # no raise
        assert VariationCapacityService.is_over_capacity(new) is False

    def test_capacity_cannot_drop_below_current_occupancy(self, tenant, dsd):
        from apps.commissioning.errors import (
            ShareTypeVariationCapacityBelowOccupancy,
        )

        variation = ShareTypeVariationFactory(capacity=10)
        _confirmed(variation, dsd, quantity=6)  # 6 active for current+future weeks
        # A JasminError (not a DRF ValidationError) → propagates out of is_valid;
        # the viewset's exception handler turns it into a 400.
        with pytest.raises(ShareTypeVariationCapacityBelowOccupancy):
            ShareTypeVariationSerializer(
                variation, data={"capacity": 3}, partial=True
            ).is_valid()

    def test_capacity_edit_at_or_above_occupancy_ok(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=10)
        _confirmed(variation, dsd, quantity=6)
        ser = ShareTypeVariationSerializer(
            variation, data={"capacity": 6}, partial=True
        )
        assert ser.is_valid(), ser.errors

    def _serialize_with_window(
        self, variation, user=None, year=2026, delivery_week=1, num_weeks=104
    ):
        request = APIRequestFactory().get(
            "/",
            {"year": year, "delivery_week": delivery_week, "num_weeks": num_weeks},
        )
        drf_request = Request(request)
        # An authenticated (office/member) reader sees the exact occupancy;
        # leaving ``user`` unset keeps the request anonymous, which triggers the
        # public availability-only mask.
        if user is not None:
            drf_request.user = user
        return ShareTypeVariationSerializer(
            variation, context={"request": drf_request}
        ).data

    def test_capacity_by_week_is_none_without_window(self, tenant, dsd):
        # No year/delivery_week on the request → the term-aware field stays null
        # (only the flat today-snapshot fields are populated).
        variation = ShareTypeVariationFactory(capacity=5)
        data = ShareTypeVariationSerializer(variation).data
        assert data["capacity_by_week"] is None

    def test_capacity_by_week_marks_full_weeks_within_the_term(self, tenant, user, dsd):
        # A single confirmed sub filling the cap for the whole _SPAN
        # (2026-01-05 → 2027-01-03) makes every week IT covers full (free 0),
        # while weeks outside its term stay free. ISO week keys are unpadded
        # ("2026-2"), matching the station-day serializer. Authenticated
        # (office) reader → exact occupancy, no masking.
        variation = ShareTypeVariationFactory(capacity=5)
        _confirmed(variation, dsd, quantity=5)
        data = self._serialize_with_window(variation, user=user)
        by_week = data["capacity_by_week"]
        # 2026-01-05 (valid_from, Monday) is ISO week 2 of 2026 → full.
        assert by_week["2026-2"]["occupied"] == 5
        assert by_week["2026-2"]["free"] == 0
        # ISO week 1 (2025-12-29 → 2026-01-04) predates the term → empty.
        assert by_week["2026-1"]["occupied"] == 0
        assert by_week["2026-1"]["free"] == 5
        # Office keeps the raw cap.
        assert data["capacity"] == 5

    def test_capacity_by_week_masked_for_anonymous(self, tenant, dsd):
        # Public registration (anonymous) reads must not leak exact occupancy or
        # the raw cap: a full week still reads full (free 0) and an open week
        # still reads available (free 99), but the subscriber count is hidden.
        variation = ShareTypeVariationFactory(capacity=5)
        _confirmed(variation, dsd, quantity=5)
        data = self._serialize_with_window(variation)  # no user → anonymous
        by_week = data["capacity_by_week"]
        # Full term week: occupancy hidden, still reads full.
        assert by_week["2026-2"]["occupied"] == 0
        assert by_week["2026-2"]["free"] == 0
        # Empty week: occupancy hidden, still reads available.
        assert by_week["2026-1"]["occupied"] == 0
        assert by_week["2026-1"]["free"] == 99
        # Raw cap is never exposed anonymously.
        assert data["capacity"] is None

    def test_anonymous_readers_get_no_planning_or_packing_fields(
        self, tenant, user, dsd
    ):
        variation = ShareTypeVariationFactory(capacity=5)
        hidden = set(SHARE_SIZE_INTERNAL_FIELDS)

        for_anonymous = self._serialize_with_window(variation)
        for_office = self._serialize_with_window(variation, user=user)

        assert hidden.isdisjoint(for_anonymous)
        assert hidden <= set(for_office)
        assert "has_deliveries" not in for_anonymous
        # What the registration wizard shows and prices a size by stays.
        assert {"id", "size", "share_type", "active_price_per_delivery"} <= set(
            for_anonymous
        )

    def test_waiting_list_reason_variation_full(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=1)
        _confirmed(variation, dsd, quantity=1)  # fills the cap
        queued = _confirmed(variation, dsd, quantity=1, on_waiting_list=True)
        reason = SubscriptionService._infer_waiting_list_reason(queued)
        assert reason == Subscription.WaitingListReason.VARIATION_FULL

    def test_waiting_list_reason_manual_when_nothing_full(self, tenant, dsd):
        # Ample variation capacity + an unfilled station-day: neither gate is
        # full, so a queued sub reflects a manual office decision.
        variation = ShareTypeVariationFactory(capacity=1000)
        queued = _confirmed(variation, dsd, quantity=1, on_waiting_list=True)
        reason = SubscriptionService._infer_waiting_list_reason(queued)
        assert reason == Subscription.WaitingListReason.MANUAL


# A cancellation stamped at the frozen instant, taking effect on Sunday
# 2026-09-27; the member keeps getting boxes until then.
_EFFECTIVE = datetime.date(2026, 9, 27)


def _under_notice(variation, dsd, *, effective=_EFFECTIVE, **extra):
    """A confirmed subscription cancelled now, as ``cancel_subscription`` leaves
    it (``valid_until`` cut to the effective date) unless ``extra`` says
    otherwise."""
    extra.setdefault("valid_until", effective)
    return _confirmed(
        variation,
        dsd,
        cancelled_at=timezone.now(),
        cancelled_effective_at=effective,
        **extra,
    )


def _new(variation, dsd, valid_from):
    """A subscription to confirm, holding no slot of its own yet."""
    return _confirmed(variation, dsd, valid_from=valid_from, admin_confirmed=False)


@pytest.mark.django_db
class TestUnderNotice:
    """A cancelled subscription holds its slot until its cancellation takes
    effect."""

    def test_it_counts_until_the_cancellation_takes_effect(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=1)
        _under_notice(variation, dsd)
        before = _new(variation, dsd, datetime.date(2026, 8, 3))
        after = _new(variation, dsd, datetime.date(2026, 9, 28))

        with pytest.raises(ShareTypeVariationOverCapacity):
            VariationCapacityService.assert_capacity_available(before)
        VariationCapacityService.assert_capacity_available(after)  # no raise

    def test_a_member_exit_ends_it_at_the_exit_date(self, tenant, dsd):
        # A member exit stamps only the cancellation; valid_until runs on.
        variation = ShareTypeVariationFactory(capacity=1)
        _under_notice(
            variation,
            dsd,
            effective=datetime.date(2026, 9, 30),  # a Wednesday
            valid_until=_SPAN["valid_until"],
        )
        during = _new(variation, dsd, datetime.date(2026, 9, 28))
        after = _new(variation, dsd, datetime.date(2026, 10, 5))

        with pytest.raises(ShareTypeVariationOverCapacity):
            VariationCapacityService.assert_capacity_available(during)
        VariationCapacityService.assert_capacity_available(after)  # no raise

    def test_a_cancellation_already_in_effect_counts_nothing(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=1)
        _under_notice(variation, dsd, effective=datetime.date(2026, 7, 12))
        new = _new(variation, dsd, datetime.date(2026, 7, 20))

        VariationCapacityService.assert_capacity_available(new)  # no raise

    def test_a_cancelled_offer_holds_nothing(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=1)
        _under_notice(
            variation,
            dsd,
            admin_confirmed=False,
            on_waiting_list=False,
            waiting_list_status=Subscription.WaitingListStatus.CONFIRMED,
        )
        new = _new(variation, dsd, datetime.date(2026, 8, 3))

        VariationCapacityService.assert_capacity_available(new)  # no raise

    def test_the_weekly_counts_end_with_the_cancellation(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=5)
        _under_notice(variation, dsd)

        counts = VariationCapacityService.capacity_counts_by_week(
            variation_ids=[variation.pk], year_weeks=[(2026, 39), (2026, 40)]
        )

        assert counts == {(variation.pk, 2026, 39): 1}

    def test_it_is_a_floor_for_lowering_the_capacity(self, tenant, dsd):
        variation = ShareTypeVariationFactory(capacity=5)
        _under_notice(variation, dsd, quantity=2)

        assert (
            VariationCapacityService.peak_occupied_from_week(
                variation_id=variation.pk, from_date=datetime.date(2026, 8, 3)
            )
            == 2
        )
