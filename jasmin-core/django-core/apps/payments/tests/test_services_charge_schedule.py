"""Unit tests for `apps.payments.services.ChargeScheduleService`.

The generator is the heart of the billing subsystem. We cover:
    - period iteration (cycle math)
    - EXACT_PER_PERIOD vs SMOOTHED strategies
    - joker exclusion driven by TenantSettings
    - idempotency (re-running doesn't duplicate; respects locked rows)
    - empty / missing-price edge cases
    - due_date placement from `billing_due_day_of_month`
"""

from __future__ import annotations

import datetime
import logging
from decimal import Decimal

import pytest
import time_machine
from django.utils import timezone

from apps.commissioning.models import ShareDelivery, Subscription
from apps.commissioning.services.member_cancellation import _force_end_subscription
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    PaymentCycleFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)
from apps.payments.constants import (
    BillingRunStatus,
    ChargeStatus,
    PaymentMethodOptions,
)
from apps.payments.models import BillingRun, ChargeSchedule
from apps.payments.services import ChargeScheduleService, _iter_cycle_periods
from apps.shared.tenants.models import TenantSettings


# ---------------------------------------------------------------------------
# _iter_cycle_periods (pure helper)
# ---------------------------------------------------------------------------
class TestIterCyclePeriods:
    def test_monthly_one_year(self):
        periods = list(
            _iter_cycle_periods(
                datetime.date(2026, 1, 1), datetime.date(2026, 12, 31), "MONTHLY"
            )
        )
        assert len(periods) == 12
        assert periods[0].start == datetime.date(2026, 1, 1)
        # First period ends one day before the next starts.
        assert periods[1].start == datetime.date(2026, 2, 1)
        assert periods[0].end == datetime.date(2026, 1, 31)
        assert periods[-1].end == datetime.date(2026, 12, 31)

    def test_weekly(self):
        periods = list(
            _iter_cycle_periods(
                datetime.date(2026, 1, 5), datetime.date(2026, 1, 25), "WEEKLY"
            )
        )
        assert len(periods) == 3
        assert periods[0].end == datetime.date(2026, 1, 11)

    def test_quarterly(self):
        periods = list(
            _iter_cycle_periods(
                datetime.date(2026, 1, 1), datetime.date(2026, 12, 31), "QUARTERLY"
            )
        )
        assert len(periods) == 4

    def test_last_period_clamped_to_valid_until(self):
        periods = list(
            _iter_cycle_periods(
                datetime.date(2026, 1, 1), datetime.date(2026, 1, 20), "MONTHLY"
            )
        )
        assert len(periods) == 1
        assert periods[0].end == datetime.date(2026, 1, 20)

    def test_day31_start_recovers_month_end(self):
        # A day-31 anchor must snap BACK to month-end when the month allows
        # (Mar/May 31), not ratchet down to the 28th for the rest of the term (as
        # re-adding a month to the previous, clamped start would).
        periods = list(
            _iter_cycle_periods(
                datetime.date(2026, 1, 31), datetime.date(2026, 5, 31), "MONTHLY"
            )
        )
        starts = [p.start for p in periods]
        assert starts == [
            datetime.date(2026, 1, 31),
            datetime.date(2026, 2, 28),  # Feb has no 31
            datetime.date(2026, 3, 31),  # recovered (not 03-28)
            datetime.date(2026, 4, 30),  # Apr has no 31
            datetime.date(2026, 5, 31),  # recovered (not 05-28)
        ]
        # Contiguous: each period ends the day before the next begins.
        for cur, nxt in zip(periods, periods[1:], strict=False):
            assert cur.end == nxt.start - datetime.timedelta(days=1)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_deliveries_for_subscription(subscription, weeks, *, joker_weeks=()):
    """Create one ShareDelivery per (year, week) tuple for the subscription.

    Reuses the SharesDeliveryDay already created via the subscription fixture
    (overlap_unique_fields=("day_number",) makes a second one with the same
    day_number raise a ValidationError).
    Pass week numbers in `joker_weeks` to mark those rows as `joker_taken`.
    """
    delivery_day = subscription.default_delivery_station_day.delivery_day
    deliveries = []
    for year, week in weeks:
        share = ShareFactory(
            year=year,
            delivery_week=week,
            delivery_day=delivery_day,
            share_type_variation=subscription.share_type_variation,
        )
        sd = ShareDeliveryFactory(
            share=share,
            subscription=subscription,
            delivery_station_day=subscription.default_delivery_station_day,
            joker_taken=(year, week) in joker_weeks,
        )
        deliveries.append(sd)
    return deliveries


# ---------------------------------------------------------------------------
# regenerate_for_subscription — EXACT_PER_PERIOD
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestExactStrategy:
    def test_each_delivery_billed_in_its_period(
        self, tenant, tenant_settings, subscription
    ):
        # Subscription valid_from = 2026-01-05 (Mon). Monthly periods are
        # anchored to that date: P0 = 01-05 → 02-04, P1 = 02-05 → 03-04, ...
        # ISO weeks (Wed delivery): w2=Jan 7, w3=Jan 14, w4=Jan 21 (all in P0),
        # w7=Feb 11 (in P1).
        _make_deliveries_for_subscription(
            subscription,
            [(2026, 2), (2026, 3), (2026, 4), (2026, 7)],
        )

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription).order_by(
            "period_start"
        )
        # 12 monthly periods are always created (whole subscription term).
        assert charges.count() == 12

        jan = charges.first()
        feb = charges.all()[1]
        # 3 deliveries × 10.00 × qty 1
        assert jan.expected_amount == Decimal("30.00")
        assert feb.expected_amount == Decimal("10.00")
        # Empty months bill zero, not skipped.
        assert charges.last().expected_amount == Decimal("0.00")

    def test_failed_period_under_exact_is_flagged_not_silently_dropped(
        self, tenant, tenant_settings, subscription
    ):
        """A FAILED (bank-returned) charge under EXACT is neither
        re-billed nor absorbed into other periods, so the owed amount would
        vanish silently. Until the reconciliation endpoint exists, regenerate
        surfaces it as an operator-actionable error and never creates a
        duplicate row (the (subscription, period_start) unique constraint)."""
        from unittest.mock import patch

        _make_deliveries_for_subscription(subscription, [(2026, 2), (2026, 3)])
        ChargeScheduleService.regenerate_for_subscription(subscription)

        # Simulate the future reconciliation path marking a charge FAILED — no
        # production writer sets FAILED today.
        failed = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        failed.status = ChargeStatus.FAILED
        failed.save(update_fields=["status"])

        with patch("apps.payments.services.logger") as mock_logger:
            ChargeScheduleService.regenerate_for_subscription(subscription)

        assert any(
            "FAILED charge for period" in call.args[0]
            for call in mock_logger.error.call_args_list
        )
        # The FAILED row is preserved; no duplicate PLANNED row for its period.
        assert (
            ChargeSchedule.objects.filter(
                subscription=subscription, period_start=failed.period_start
            ).count()
            == 1
        )

    @pytest.mark.parametrize(("dropped", "flagged"), [(True, True), (False, False)])
    def test_an_issued_charge_worth_more_than_its_deliveries_is_flagged(
        self, tenant, tenant_settings, subscription, dropped, flagged
    ):
        """EXACT keeps an issued charge whose period then loses a delivery; the
        difference is owed back out-of-band."""
        from unittest.mock import patch

        deliveries = _make_deliveries_for_subscription(
            subscription, [(2026, 2), (2026, 3)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)
        issued = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        issued.status = ChargeStatus.ISSUED
        issued.save(update_fields=["status"])
        if dropped:
            deliveries[1].joker_taken = True
            deliveries[1].save(update_fields=["joker_taken"])

        with patch("apps.payments.services.logger") as mock_logger:
            ChargeScheduleService.regenerate_for_subscription(subscription)

        assert flagged == any(
            "EXACT over-collection" in call.args[0]
            for call in mock_logger.error.call_args_list
        )
        issued.refresh_from_db()
        assert issued.expected_amount == Decimal("20.00")

    @pytest.mark.parametrize(
        ("status", "flagged"),
        [
            (ChargeStatus.ISSUED, True),
            (ChargeStatus.PAID, True),
            (ChargeStatus.WAIVED, False),
            (ChargeStatus.FAILED, False),
        ],
    )
    def test_an_issued_charge_for_a_period_after_the_new_end_is_flagged(
        self, tenant, tenant_settings, subscription, status, flagged
    ):
        """A cancellation that moves the end before an already issued period
        keeps that charge; EXACT names it, as it is owed back out-of-band."""
        from unittest.mock import patch

        ChargeScheduleService.regenerate_for_subscription(subscription)
        june = ChargeSchedule.objects.get(
            subscription=subscription, period_start=datetime.date(2026, 6, 5)
        )
        june.status = status
        june.expected_amount = Decimal("40.00")
        june.save(update_fields=["status", "expected_amount"])
        Subscription.objects.filter(pk=subscription.pk).update(
            valid_until=datetime.date(2026, 3, 29)
        )
        subscription.refresh_from_db()

        with patch("apps.payments.services.logger") as mock_logger:
            ChargeScheduleService.regenerate_for_subscription(subscription)

        june_errors = [
            call.args[0]
            for call in mock_logger.error.call_args_list
            if call.args[2:3] == (datetime.date(2026, 6, 5),)
        ]
        assert len(june_errors) == (1 if flagged else 0)
        assert all("EXACT over-collection" in message for message in june_errors)
        june.refresh_from_db()
        assert (june.status, june.expected_amount) == (status, Decimal("40.00"))

    def test_due_day_drives_due_date(self, tenant, tenant_settings, subscription):
        tenant_settings.billing_due_day_of_month = 15
        tenant_settings.save()

        ChargeScheduleService.regenerate_for_subscription(subscription)

        for c in ChargeSchedule.objects.filter(subscription=subscription):
            assert c.due_date.day == 15

    def test_due_day_capped_at_28(self, tenant, tenant_settings, subscription):
        # Even if a tenant managed to set 31, the helper caps at 28.
        tenant_settings.billing_due_day_of_month = 31
        tenant_settings.save(update_fields=["billing_due_day_of_month"])
        # bypass clean() to confirm services.py defends itself

        ChargeScheduleService.regenerate_for_subscription(subscription)
        charges = list(
            ChargeSchedule.objects.filter(subscription=subscription).order_by(
                "period_start"
            )
        )
        for c in charges:
            # Capped at 28 — never 29/30/31 — and always inside its own period.
            assert c.due_date.day <= 28
            assert c.period_start <= c.due_date <= c.period_end
        # Every full-length monthly period lands exactly on the 28th; only the
        # final short period (…-12-27) clamps its 28th back to the period end.
        assert all(c.due_date.day == 28 for c in charges[:-1])
        assert charges[-1].due_date == datetime.date(2026, 12, 27)


# ---------------------------------------------------------------------------
# regenerate_for_subscription — SMOOTHED
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestSmoothedStrategy:
    def test_total_split_evenly(self, tenant, tenant_settings, subscription):
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()

        # 12 deliveries × 10€ = 120€ total → 12 monthly cycles → 10€/cycle
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 14)]
        )

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription)
        assert charges.count() == 12
        amounts = {c.expected_amount for c in charges}
        assert amounts == {Decimal("10.00")}

    def test_uneven_total_sums_exactly_to_term_total(
        self, tenant, tenant_settings, subscription
    ):
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()

        # 5 deliveries × 10€ = 50€ smoothed over 12 monthly cycles. 50/12 is
        # inexact, so the per-cycle amounts are allocated (largest remainder)
        # to sum EXACTLY to 50.00 — no drift over the term. A uniform
        # 4.17/cycle would over-charge 0.04 (12 × 4.17 = 50.04).
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 7)]
        )

        ChargeScheduleService.regenerate_for_subscription(subscription)
        charges = ChargeSchedule.objects.filter(subscription=subscription)
        amounts = [c.expected_amount for c in charges]

        assert len(amounts) == 12
        # The whole point: the multiset sums to the true total, not 50.04.
        assert sum(amounts) == Decimal("50.00")
        # Each cycle is a clean 2dp amount differing by at most one cent:
        # 8 cycles at 4.17 + 4 cycles at 4.16 = 50.00.
        assert set(amounts) <= {Decimal("4.16"), Decimal("4.17")}
        assert amounts.count(Decimal("4.17")) == 8
        assert amounts.count(Decimal("4.16")) == 4

    def test_remaining_split_over_unlocked_after_some_issued(
        self, tenant, tenant_settings, subscription
    ):
        """Once some periods are ISSUED, SMOOTHED must split only the REMAINING
        amount over the still-unlocked periods, so sum(all charges) stays equal
        to the term total. Splitting the FULL recomputed total across ALL
        periods would make the unlocked share plus the kept locked amounts
        over-/under-collect the difference."""
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()

        # 12 deliveries × 10€ = 120€ → 10€/period across 12 monthly periods.
        deliveries = _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 14)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)

        # Lock (ISSUE) the first two periods at 10.00 each (20€ collected).
        charges = list(
            ChargeSchedule.objects.filter(subscription=subscription).order_by(
                "period_start"
            )
        )
        for c in charges[:2]:
            c.status = ChargeStatus.ISSUED
            c.save(allow_immutable_change=True)

        # Two deliveries drop out → new term total = 10 × 10 = 100€.
        ShareDelivery.objects.filter(
            pk__in=[delivery.pk for delivery in deliveries[10:]]
        ).delete()
        ChargeScheduleService.regenerate_for_subscription(subscription)

        all_charges = ChargeSchedule.objects.filter(subscription=subscription)
        # The invariant SMOOTHED exists to hold: total billed == term total.
        assert sum(c.expected_amount for c in all_charges) == Decimal("100.00")
        issued = all_charges.filter(status=ChargeStatus.ISSUED)
        assert sum(c.expected_amount for c in issued) == Decimal("20.00")
        # Remaining 80€ smoothed over the 10 still-unlocked periods → 8.00 each.
        planned = all_charges.filter(status=ChargeStatus.PLANNED)
        assert planned.count() == 10
        assert {c.expected_amount for c in planned} == {Decimal("8.00")}

    def test_overcollected_smoothed_never_creates_negative_charges(
        self, tenant, tenant_settings, subscription, caplog
    ):
        """If the locked (ISSUED) periods already collected MORE than the
        recomputed term total — later deliveries dropped after early periods
        were issued — the still-unlocked periods bill 0, never a NEGATIVE
        charge (which a SEPA pain.008 can't carry; the bank rejects the batch).
        The over-collection is a refund owed back out-of-band — and it must
        surface as an operator-actionable WARNING, not silently."""
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()

        # 12 deliveries × 10€ = 120€ → 10€/period across 12 periods.
        deliveries = _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 14)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)

        # Issue the first two periods (20€ locked).
        for c in list(
            ChargeSchedule.objects.filter(subscription=subscription).order_by(
                "period_start"
            )
        )[:2]:
            c.status = ChargeStatus.ISSUED
            c.save(allow_immutable_change=True)

        # Collapse to a single delivery → new term total = 10€ < 20€ locked.
        ShareDelivery.objects.filter(
            pk__in=[delivery.pk for delivery in deliveries[1:]]
        ).delete()
        # The apps.payments logger sets propagate=False, so caplog's root handler
        # never sees it — attach caplog's handler to the logger directly.
        payments_logger = logging.getLogger("apps.payments.services")
        payments_logger.addHandler(caplog.handler)
        try:
            ChargeScheduleService.regenerate_for_subscription(subscription)
        finally:
            payments_logger.removeHandler(caplog.handler)

        all_charges = ChargeSchedule.objects.filter(subscription=subscription)
        # No negative charge anywhere.
        assert all(c.expected_amount >= Decimal("0.00") for c in all_charges)
        # The unlocked periods clamp to 0 rather than refunding via a negative.
        planned = all_charges.filter(status=ChargeStatus.PLANNED)
        assert {c.expected_amount for c in planned} == {Decimal("0.00")}
        # Issued amounts untouched; total never goes below what was collected.
        assert sum(c.expected_amount for c in all_charges) == Decimal("20.00")
        # The over-collection is logged (10€ owed back), not swallowed.
        assert any("over-collection" in r.message for r in caplog.records), (
            "expected a SMOOTHED over-collection WARNING"
        )

    def test_no_period_after_a_member_exit_is_billed(
        self, tenant, tenant_settings, subscription, caplog
    ):
        """The member exit force-ends a subscription through
        ``cancelled_effective_at`` and keeps ``valid_until``, so the monthly
        periods still run to December. The term total is split over the
        periods up to the exit; the ones after it bill 0."""
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()
        # 12 deliveries × 10€ = 120€, the last on 2026-03-25 (ISO week 13).
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 14)]
        )
        exit_date = datetime.date(2026, 3, 31)

        # Stamps the cancellation, drops the deliveries after the exit (none
        # here) and re-plans the charges.
        payments_logger = logging.getLogger("apps.payments.services")
        payments_logger.addHandler(caplog.handler)
        try:
            _force_end_subscription(
                subscription, effective=exit_date, now=timezone.now(), cancelled_by=None
            )
        finally:
            payments_logger.removeHandler(caplog.handler)

        charges = list(
            ChargeSchedule.objects.filter(subscription=subscription).order_by(
                "period_start"
            )
        )
        assert len(charges) == 12
        # The periods from 01-05, 02-05 and 03-05 share the 120€.
        by_exit = [c.expected_amount for c in charges if c.period_start <= exit_date]
        assert by_exit == [Decimal("40.00")] * 3
        after_exit = {c.expected_amount for c in charges if c.period_start > exit_date}
        assert after_exit == {Decimal("0.00")}
        # Everything owed found a period, so nothing is reported as unbilled.
        assert not any("under-collection" in r.getMessage() for r in caplog.records)

    def test_rest_owed_at_a_force_end_is_logged_not_billed_after_it(
        self, tenant, tenant_settings, subscription, caplog
    ):
        """A force-end can come after every period up to it was issued, while
        the boxes delivered before it are still partly unpaid. No period after
        the end may bill them, so those stay at 0 and the amount owed is logged
        as an error, to be billed out-of-band."""
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()
        # 24 deliveries × 10€ = 240€, the last on 2026-06-17 (ISO week 25):
        # 20€ in each of the twelve monthly periods.
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 26)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)
        charges = list(
            ChargeSchedule.objects.filter(subscription=subscription).order_by(
                "period_start"
            )
        )
        # The six periods from 01-05 to 06-05 are issued: 120€ of the 240€.
        for charge in charges[:6]:
            charge.status = ChargeStatus.ISSUED
            charge.save(allow_immutable_change=True)
        exit_date = datetime.date(2026, 6, 30)

        payments_logger = logging.getLogger("apps.payments.services")
        payments_logger.addHandler(caplog.handler)
        try:
            _force_end_subscription(
                subscription, effective=exit_date, now=timezone.now(), cancelled_by=None
            )
        finally:
            payments_logger.removeHandler(caplog.handler)

        after_exit = ChargeSchedule.objects.filter(
            subscription=subscription, period_start__gt=exit_date
        )
        assert after_exit.count() == 6
        assert {c.expected_amount for c in after_exit} == {Decimal("0.00")}
        issued = ChargeSchedule.objects.filter(
            subscription=subscription, status=ChargeStatus.ISSUED
        )
        assert sum(c.expected_amount for c in issued) == Decimal("120.00")
        # The other 120€ is owed for boxes delivered before the end.
        assert any(
            "under-collection" in message
            and str(subscription.pk) in message
            and "120.00" in message
            for message in (r.getMessage() for r in caplog.records)
        ), "expected the unbilled 120€ to be logged as a SMOOTHED under-collection"


# ---------------------------------------------------------------------------
# Solidarity pricing → charge materialization seam
#
# A member-chosen below-reference solidarity price is snapshotted verbatim into
# ``Subscription.price_per_delivery`` by the subscribe path; the generator reads
# it directly (no branch distinguishing a solidarity price from an office-set
# one). These pin that the chosen 8.00/delivery flows through to
# ``expected_amount`` unmodified — a regression dropping/rounding it during
# materialization would otherwise pass CI (every other test prices at 10.00).
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestSolidarityPriceMaterialization:
    def test_exact_uses_chosen_solidarity_price(
        self, tenant, tenant_settings, subscription
    ):
        # 8.00/delivery (below the 10.00 reference), 3 deliveries in P0 (Jan).
        subscription.price_per_delivery = Decimal("8.00")
        subscription.save(update_fields=["price_per_delivery"])
        _make_deliveries_for_subscription(
            subscription, [(2026, 2), (2026, 3), (2026, 4)]
        )

        ChargeScheduleService.regenerate_for_subscription(subscription)

        jan = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        # 3 deliveries × 8.00 × qty 1 — the chosen solidarity price, not 10.00.
        assert jan.expected_amount == Decimal("24.00")

    def test_smoothed_term_total_uses_chosen_solidarity_price(
        self, tenant, tenant_settings, subscription
    ):
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()

        # 12 deliveries × 8.00 = 96.00 smoothed over 12 monthly cycles → 8.00 each.
        subscription.price_per_delivery = Decimal("8.00")
        subscription.save(update_fields=["price_per_delivery"])
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 14)]
        )

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription)
        assert charges.count() == 12
        # The SMOOTHED invariant: the term total is the chosen price × deliveries
        # (96.00 at 8.00/delivery), not the 120.00 the reference price would give.
        assert sum(c.expected_amount for c in charges) == Decimal("96.00")
        assert {c.expected_amount for c in charges} == {Decimal("8.00")}


# ---------------------------------------------------------------------------
# Joker handling
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestJokerHandling:
    def test_jokers_excluded_by_default(self, tenant, tenant_settings, subscription):
        # tenant_settings.bills_joker_deliveries defaults to False
        _make_deliveries_for_subscription(
            subscription,
            [(2026, 2), (2026, 3), (2026, 4)],
            joker_weeks={(2026, 3)},  # one is a joker
        )

        ChargeScheduleService.regenerate_for_subscription(subscription)

        jan = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        # Only 2 of 3 January deliveries count → 20€
        assert jan.expected_amount == Decimal("20.00")

    def test_jokers_included_when_setting_enabled(
        self, tenant, tenant_settings, subscription
    ):
        tenant_settings.bills_joker_deliveries = True
        tenant_settings.save()

        _make_deliveries_for_subscription(
            subscription,
            [(2026, 2), (2026, 3), (2026, 4)],
            joker_weeks={(2026, 3)},
        )

        ChargeScheduleService.regenerate_for_subscription(subscription)

        jan = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        assert jan.expected_amount == Decimal("30.00")


# ---------------------------------------------------------------------------
# Idempotency + locked rows
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestIdempotency:
    def test_rerun_produces_same_count(self, tenant, tenant_settings, subscription):
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 6)]
        )

        first = ChargeScheduleService.regenerate_for_subscription(subscription)
        second = ChargeScheduleService.regenerate_for_subscription(subscription)
        assert first == second
        assert ChargeSchedule.objects.filter(subscription=subscription).count() == 12

    def test_issued_rows_are_preserved(self, tenant, tenant_settings, subscription):
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 6)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)

        # Lock the January charge by flipping it to ISSUED with a custom amount.
        jan = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        jan.expected_amount = Decimal("99.99")
        jan.status = ChargeStatus.ISSUED
        jan.save(allow_immutable_change=True)

        ChargeScheduleService.regenerate_for_subscription(subscription)

        jan.refresh_from_db()
        # Untouched.
        assert jan.expected_amount == Decimal("99.99")
        assert jan.status == ChargeStatus.ISSUED


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestEdgeCases:
    def test_waiting_list_subscription_is_not_billed(
        self, tenant, tenant_settings, subscription
    ):
        # A waiting-list subscription must get NO billable charges — the
        # single-subscription path (confirm/materialize) must apply the same
        # on_waiting_list=False exclusion the bulk regenerate_all path does, or a
        # not-yet-committed sub silently enters the SEPA run.
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 8)]
        )
        subscription.on_waiting_list = True
        subscription.save()

        n = ChargeScheduleService.regenerate_for_subscription(subscription)

        assert n == 0
        assert not ChargeSchedule.objects.filter(subscription=subscription).exists()

    def test_no_price_produces_zero_amount_charges(
        self, tenant, tenant_settings, subscription
    ):
        subscription.price_per_delivery = None
        subscription.save()
        _make_deliveries_for_subscription(subscription, [(2026, 2)])

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription)
        assert charges.count() == 12
        assert all(c.expected_amount == Decimal("0.00") for c in charges)

    def test_no_deliveries_yields_zero_charges_in_exact(
        self, tenant, tenant_settings, subscription
    ):
        ChargeScheduleService.regenerate_for_subscription(subscription)
        charges = ChargeSchedule.objects.filter(subscription=subscription)
        assert charges.count() == 12
        assert all(c.expected_amount == Decimal("0.00") for c in charges)

    def test_no_tenant_settings_uses_safe_defaults(self, tenant, subscription):
        # Deliberately do NOT request the `tenant_settings` fixture.
        # Service should fall back to EXACT / no jokers / due day 1.
        _make_deliveries_for_subscription(subscription, [(2026, 2)])
        ChargeScheduleService.regenerate_for_subscription(subscription)
        charges = ChargeSchedule.objects.filter(subscription=subscription)
        assert charges.count() == 12
        # Due day 1 (default) precedes every period (periods start on the 5th),
        # so each due date clamps forward to its own period start.
        assert all(c.due_date == c.period_start for c in charges)


# ---------------------------------------------------------------------------
# regenerate_for_subscription — never drop a charge already bundled
# into a BillingRun.
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestRegenerateProtectsBundledCharges:
    def _bundle(self, charge) -> BillingRun:
        """Attach ``charge`` to a fresh DRAFT run, leaving it PLANNED — exactly
        the state ``create_run`` produces before ``export`` flips it to ISSUED."""
        run = BillingRun.objects.create(
            period_start=charge.period_start,
            period_end=charge.period_end,
            collection_date=charge.period_end + datetime.timedelta(days=5),
            payment_method=PaymentMethodOptions.SEPA_DIRECT_DEBIT,
            status=BillingRunStatus.DRAFT,
            total_amount=charge.expected_amount,
            charge_count=1,
            msg_id="BR-TEST-TXN1",
        )
        charge.billing_run = run
        charge.save()
        return run

    def test_bundled_planned_charge_survives_regenerate(
        self, tenant, tenant_settings, subscription
    ):
        # A PLANNED charge already bundled into a DRAFT run must not be
        # deleted + recreated by a later regenerate (which would silently drop
        # the bundled charge and let a fresh PLANNED row be swept into a SECOND
        # run → double-charge).
        _make_deliveries_for_subscription(
            subscription, [(2026, 2), (2026, 3), (2026, 4), (2026, 7)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)
        bundled = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        run = self._bundle(bundled)
        bundled_pk, bundled_period = bundled.pk, bundled.period_start

        ChargeScheduleService.regenerate_for_subscription(subscription)

        # The bundled charge is untouched (same pk, still attached to the run).
        survived = ChargeSchedule.objects.filter(pk=bundled_pk).first()
        assert survived is not None
        assert survived.billing_run_id == run.pk
        # And NO duplicate PLANNED row was recreated for that period.
        assert (
            ChargeSchedule.objects.filter(
                subscription=subscription, period_start=bundled_period
            ).count()
            == 1
        )

    def test_smoothed_does_not_rebill_bundled_amount(
        self, tenant, tenant_settings, subscription
    ):
        # Under SMOOTHED, a bundled PLANNED charge counts as
        # committed — the remaining periods must split the term total MINUS the
        # bundled amount, never re-bill it.
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 14)]
        )  # 12 × 10€ = 120€ over 12 cycles → 10€/cycle
        ChargeScheduleService.regenerate_for_subscription(subscription)
        bundled = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        self._bundle(bundled)

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription)
        # Total across ALL rows still equals the term total (120€): the bundled
        # 10€ + 11 unlocked cycles summing to 110€. Nothing re-billed twice.
        assert sum(c.expected_amount for c in charges) == Decimal("120.00")
        assert charges.count() == 12

    def test_waived_period_is_forgiven_not_respread(
        self, tenant, tenant_settings, subscription
    ):
        # A WAIVED period is a deliberate forgiveness. Under
        # SMOOTHED the remaining periods must keep their normal share and the
        # member's collectable (PLANNED) total must DROP by the waived amount —
        # the waiver must NOT be re-spread across the other periods (which would
        # claw it back, making the member pay the full term anyway).
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 14)]
        )  # 12 × 10€ = 120€ over 12 cycles → 10€/cycle
        ChargeScheduleService.regenerate_for_subscription(subscription)

        # Waive one period (goodwill); its 10€ amount stays on the row.
        waived = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        waived.status = ChargeStatus.WAIVED
        waived.save(allow_immutable_change=True)

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription)
        planned = charges.filter(status=ChargeStatus.PLANNED)
        waived_total = sum(
            c.expected_amount for c in charges.filter(status=ChargeStatus.WAIVED)
        )
        # Collectable total = term MINUS the waived amount (110€), and every
        # remaining cycle keeps its normal 10€ — NOT 120/11 ≈ 10.91 (which
        # re-spreading the forgiven 10€ would produce).
        assert (
            sum(c.expected_amount for c in planned) == Decimal("120.00") - waived_total
        )
        assert {c.expected_amount for c in planned} == {Decimal("10.00")}
        assert charges.count() == 12  # waived period preserved, not recreated

    def test_straddling_bundled_charge_unbundled_on_truncation(
        self, tenant, tenant_settings, subscription
    ):
        # A cancellation can truncate valid_until INSIDE a period whose
        # full-period charge was already bundled into a DRAFT run (period_start
        # <= valid_until < period_end). Left bundled it stays "locked" at its
        # FULL amount and would SEPA-debit the now-cancelled tail of the period.
        # Regenerate unbundles it, then drops + recreates it clamped.
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 14)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)

        # Bundle a future full-month period's charge into a DRAFT run.
        target = list(
            ChargeSchedule.objects.filter(subscription=subscription).order_by(
                "period_start"
            )
        )[5]
        run = self._bundle(target)
        target_pk, full_period_end = target.pk, target.period_end

        # Truncate the term to a Sunday strictly INSIDE the bundled period.
        offset = (6 - target.period_start.weekday()) % 7 or 7
        valid_until = target.period_start + datetime.timedelta(days=offset)
        assert target.period_start <= valid_until < full_period_end  # real straddle
        subscription.valid_until = valid_until
        subscription.save()

        ChargeScheduleService.regenerate_for_subscription(subscription)

        # No charge still bundled into the DRAFT run extends past the cut — the
        # straddling row was unbundled.
        assert not ChargeSchedule.objects.filter(
            billing_run=run, period_end__gt=valid_until
        ).exists()
        # The old full-period bundled row is gone (unbundled → deleted → recreated).
        assert not ChargeSchedule.objects.filter(pk=target_pk, billing_run=run).exists()
        # And nothing PLANNED survives for a period starting after the cut.
        assert not ChargeSchedule.objects.filter(
            subscription=subscription,
            status=ChargeStatus.PLANNED,
            period_start__gt=valid_until,
        ).exists()

    def test_bundled_charge_after_a_member_exit_is_unbundled(
        self, tenant, tenant_settings, subscription
    ):
        """The member exit ends the term through ``cancelled_effective_at``
        and keeps ``valid_until``. A charge for a period after the exit that
        already sits in a DRAFT run must leave the run, or its export would
        debit the departed member for deliveries that no longer exist."""
        # Weekly deliveries from January to June, billed EXACT per month.
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 27)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)
        # The period from 2026-05-05.
        after_exit = list(
            ChargeSchedule.objects.filter(subscription=subscription).order_by(
                "period_start"
            )
        )[4]
        assert after_exit.expected_amount > Decimal("0.00")
        run = self._bundle(after_exit)
        exit_date = datetime.date(2026, 3, 31)

        _force_end_subscription(
            subscription, effective=exit_date, now=timezone.now(), cancelled_by=None
        )

        assert not ChargeSchedule.objects.filter(billing_run=run).exists()
        assert not ChargeSchedule.objects.filter(
            subscription=subscription,
            period_start__gt=exit_date,
            expected_amount__gt=Decimal("0.00"),
        ).exists()


@pytest.mark.django_db
class TestForceEndedTerm:
    """The member exit's force-end stamps ``cancelled_effective_at`` and keeps
    ``valid_until``. The charges must stop at that end all the same, also one a
    DRAFT run holds, and also when it has passed by the time they are planned.
    The tests force-end at a given date; which date an exit picks is
    ``_force_end_date``'s rule."""

    _bundle = TestRegenerateProtectsBundledCharges._bundle

    @pytest.fixture(autouse=True)
    def _frozen_today(self):
        """Pin "today" to Monday 2026-07-06, after every end below. Autouse, so
        it is in place before ``tenant_settings`` stamps its ``valid_from`` from
        the clock; settings stamped from the real clock would not be in force
        on the pinned day."""
        with time_machine.travel(datetime.datetime(2026, 7, 6, 12, 0), tick=False):
            yield

    def test_exact_charge_of_the_period_holding_the_end_is_repriced(
        self, tenant, tenant_settings, subscription
    ):
        """The period from 2026-06-05 holds four deliveries, 40€, and its charge
        sits in a DRAFT run. The force-end drops the three after it, so the
        charge leaves the run and comes back at the one delivery left, 10€."""
        # Weekly deliveries to 2026-07-01 (ISO week 27), billed EXACT per month.
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 28)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)
        june_start = datetime.date(2026, 6, 5)
        bundled = ChargeSchedule.objects.get(
            subscription=subscription, period_start=june_start
        )
        assert bundled.expected_amount == Decimal("40.00")
        run = self._bundle(bundled)

        _force_end_subscription(
            subscription,
            effective=datetime.date(2026, 6, 14),
            now=timezone.now(),
            cancelled_by=None,
        )

        assert not ChargeSchedule.objects.filter(billing_run=run).exists()
        repriced = ChargeSchedule.objects.get(
            subscription=subscription, period_start=june_start
        )
        assert repriced.status == ChargeStatus.PLANNED
        assert repriced.expected_amount == Decimal("10.00")

    @pytest.mark.parametrize(
        ("strategy", "june_amount"),
        [
            # The one delivery up to the end, on 2026-06-10.
            (TenantSettings.BILLING_STRATEGY_EXACT, Decimal("10.00")),
            # The 23 deliveries up to the end, 230€, over the six periods
            # starting by it; the one from 2026-06-05 is the last of them.
            (TenantSettings.BILLING_STRATEGY_SMOOTHED, Decimal("38.33")),
        ],
    )
    def test_repriced_charge_bundled_again_stays_in_its_run(
        self, tenant, tenant_settings, subscription, strategy, june_amount
    ):
        """The charge of the period holding the force-end ends on it, as the
        last period of a cancelled term ends on its cut. Once a DRAFT run bundles
        it, later regenerates keep it there; taking it out again would let the
        run export without it and leave it unbilled."""
        tenant_settings.billing_strategy = strategy
        tenant_settings.save()
        # Confirmed, so the office's "regenerate" over every subscription takes
        # this one in.
        Subscription.objects.filter(pk=subscription.pk).update(admin_confirmed=True)
        # Weekly deliveries to 2026-07-01 (ISO week 27).
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 28)]
        )
        exit_date = datetime.date(2026, 6, 14)
        _force_end_subscription(
            subscription, effective=exit_date, now=timezone.now(), cancelled_by=None
        )
        repriced = ChargeSchedule.objects.get(
            subscription=subscription, period_start=datetime.date(2026, 6, 5)
        )
        assert repriced.expected_amount == june_amount
        run = self._bundle(repriced)

        ChargeScheduleService.regenerate_for_subscription(subscription)
        ChargeScheduleService.regenerate_all()

        still_bundled = ChargeSchedule.objects.get(billing_run=run)
        assert still_bundled.pk == repriced.pk
        assert still_bundled.expected_amount == june_amount
        assert still_bundled.period_end == exit_date

    def test_smoothed_charge_of_the_period_holding_the_end_takes_the_rest_owed(
        self, tenant, tenant_settings, subscription
    ):
        """Under SMOOTHED the periods up to the one from 2026-05-05 are issued and
        the one from 2026-06-05 sits in a DRAFT run at its even share. After the
        force-end that charge leaves the run and bills what the boxes delivered
        up to the end still owe; no period after the end bills anything."""
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()
        # 51 deliveries × 10€ = 510€, Wednesdays from 2026-01-07 to 2026-12-23:
        # 42.50€ in each of the twelve monthly periods.
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 53)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)
        charges = list(
            ChargeSchedule.objects.filter(subscription=subscription).order_by(
                "period_start"
            )
        )
        assert {c.expected_amount for c in charges} == {Decimal("42.50")}
        # The five periods from 01-05 to 05-05 are issued: 212.50€.
        for charge in charges[:5]:
            charge.status = ChargeStatus.ISSUED
            charge.save(allow_immutable_change=True)
        june_start = charges[5].period_start
        run = self._bundle(charges[5])

        _force_end_subscription(
            subscription,
            effective=datetime.date(2026, 6, 14),
            now=timezone.now(),
            cancelled_by=None,
        )

        assert not ChargeSchedule.objects.filter(billing_run=run).exists()
        charges_after_exit = ChargeSchedule.objects.filter(subscription=subscription)
        # The 23 boxes up to 2026-06-10 cost 230€, of which 212.50€ are issued.
        june_charge = charges_after_exit.get(period_start=june_start)
        assert june_charge.expected_amount == Decimal("17.50")
        assert sum(c.expected_amount for c in charges_after_exit) == Decimal("230.00")

    def test_an_end_before_the_term_starts_leaves_nothing_to_collect(
        self, tenant, tenant_settings, subscription
    ):
        """A force-end before ``valid_from`` puts the effective end before the
        term starts. Its charges are still re-planned, every one at 0 and out of its
        DRAFT run, rather than skipped like an inverted term."""
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 14)]
        )
        ChargeScheduleService.regenerate_for_subscription(subscription)
        first_charge = (
            ChargeSchedule.objects.filter(subscription=subscription)
            .order_by("period_start")
            .first()
        )
        assert first_charge.expected_amount > Decimal("0.00")
        run = self._bundle(first_charge)

        _force_end_subscription(
            subscription,
            effective=datetime.date(2026, 1, 4),
            now=timezone.now(),
            cancelled_by=None,
        )

        assert not ChargeSchedule.objects.filter(billing_run=run).exists()
        assert not ChargeSchedule.objects.filter(
            subscription=subscription, expected_amount__gt=Decimal("0.00")
        ).exists()

    def test_delivery_dated_after_the_end_is_not_billed(
        self, tenant, tenant_settings, subscription
    ):
        """Billing stops at the force-end even while a delivery dated after it
        is still stored; the force-end drops them, the planner doesn't count on
        it. Under EXACT the period holding the end bills only the delivery
        before it, and the periods after it plan 0."""
        # Weekly deliveries to 2026-06-10 (ISO week 24).
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 25)]
        )
        exit_date = datetime.date(2026, 6, 14)
        _force_end_subscription(
            subscription, effective=exit_date, now=timezone.now(), cancelled_by=None
        )
        # 2026-06-17 in the period from 2026-06-05, 2026-07-22 in the next one.
        _make_deliveries_for_subscription(subscription, [(2026, 25), (2026, 30)])

        ChargeScheduleService.regenerate_for_subscription(subscription)

        june_charge = ChargeSchedule.objects.get(
            subscription=subscription, period_start=datetime.date(2026, 6, 5)
        )
        assert june_charge.expected_amount == Decimal("10.00")
        assert not ChargeSchedule.objects.filter(
            subscription=subscription,
            period_start__gt=exit_date,
            expected_amount__gt=Decimal("0.00"),
        ).exists()


@pytest.mark.django_db
class TestStrategyDeliverySetAlignment:
    """EXACT and SMOOTHED must bill the SAME delivery set — a delivery
    dated outside [valid_from, valid_until] is billed by neither."""

    def test_smoothed_excludes_out_of_term_delivery(
        self, tenant, tenant_settings, subscription
    ):
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save()
        # 6 in-term deliveries (weeks 2-7 = Jan-Feb) + 1 in week 20 (May).
        _make_deliveries_for_subscription(
            subscription, [(2026, w) for w in range(2, 8)] + [(2026, 20)]
        )
        # Truncate the term so the week-20 delivery falls OUTSIDE it.
        subscription.valid_until = datetime.date(2026, 3, 29)  # Sunday
        subscription.save()

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription)
        # 6 in-term × 10€ = 60€. Without the clamp the stray week-20 delivery
        # would inflate the SMOOTHED term total to 70€.
        assert sum(c.expected_amount for c in charges) == Decimal("60.00")


# ---------------------------------------------------------------------------
# On-off opt-out exclusion
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestOptinExclusion:
    """Billing must drop on-off (``requires_optin``) deliveries the member
    opted out of — the ONLY place this happens is the Python property
    ``ShareDelivery.is_opted_in_for_delivery`` (payments/services.py). Without a
    ``requires_optin`` variation the filter is a silent pass-through, so an
    overbilling regression would go unnoticed."""

    def _optin_subscription(self, tenant_settings, member):
        # A requires_optin variation can only be saved once the tenant opts in.
        tenant_settings.allows_share_type_variation_optin = True
        tenant_settings.save(update_fields=["allows_share_type_variation_optin"])
        share_type = ShareTypeFactory(valid_from=datetime.date(2026, 1, 5))
        variation = ShareTypeVariationFactory(
            share_type=share_type,
            requires_optin=True,
            default_optin_state=False,  # off by default → each row starts opted out
            valid_from=datetime.date(2026, 1, 5),
        )
        return SubscriptionFactory(
            member=member,
            share_type_variation=variation,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 12, 27),
            quantity=1,
            price_per_delivery=Decimal("10.00"),
            payment_cycle=PaymentCycleFactory(choice="MONTHLY"),
        )

    def _opt_in(self, deliveries):
        # Rows are created opted-out (default_optin_state=False, forced in
        # ShareDelivery.save on insert); flip via .update so the insert-time
        # stamp doesn't overwrite it.
        ShareDelivery.objects.filter(pk__in=[d.pk for d in deliveries]).update(
            is_opted_in=True
        )

    def test_exact_bills_only_opted_in_deliveries(
        self, tenant, tenant_settings, member
    ):
        subscription = self._optin_subscription(tenant_settings, member)
        deliveries = _make_deliveries_for_subscription(
            subscription, [(2026, 2), (2026, 3), (2026, 4), (2026, 7)]
        )
        # Opt IN 2 of the 4; the other 2 stay opted out → must not be billed.
        self._opt_in([deliveries[0], deliveries[3]])

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription)
        # 2 opted-in × 10.00 — the 2 opted-out deliveries are dropped.
        assert sum(c.expected_amount for c in charges) == Decimal("20.00")

    def test_exact_all_opted_out_bills_nothing(self, tenant, tenant_settings, member):
        subscription = self._optin_subscription(tenant_settings, member)
        _make_deliveries_for_subscription(
            subscription, [(2026, 2), (2026, 3), (2026, 4)]
        )
        # No opt-ins → every delivery is excluded → all periods bill zero.

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription)
        assert sum(c.expected_amount for c in charges) == Decimal("0.00")

    def test_smoothed_term_total_excludes_opted_out(
        self, tenant, tenant_settings, member
    ):
        tenant_settings.billing_strategy = TenantSettings.BILLING_STRATEGY_SMOOTHED
        tenant_settings.save(update_fields=["billing_strategy"])
        subscription = self._optin_subscription(tenant_settings, member)
        deliveries = _make_deliveries_for_subscription(
            subscription,
            [(2026, w) for w in range(2, 8)],  # 6 deliveries
        )
        self._opt_in(deliveries[:3])  # 3 opted in, 3 opted out

        ChargeScheduleService.regenerate_for_subscription(subscription)

        charges = ChargeSchedule.objects.filter(subscription=subscription)
        # Smoothed term total = 3 billable × 10.00, spread over the cycles.
        assert sum(c.expected_amount for c in charges) == Decimal("30.00")


@pytest.mark.django_db
class TestIsOptedInForDeliveryProperty:
    """Direct unit test of the property billing relies on, across the 4
    (requires_optin × is_opted_in) combinations. Each delivery gets its own
    weekday so the one-open-per-day_number SharesDeliveryDay guard is happy."""

    def _delivery(
        self,
        *,
        day_number,
        requires_optin,
        is_opted_in,
        tenant_settings,
        donation_joker_taken=False,
    ):
        if requires_optin:
            tenant_settings.allows_share_type_variation_optin = True
            tenant_settings.save(update_fields=["allows_share_type_variation_optin"])
        variation = ShareTypeVariationFactory(
            requires_optin=requires_optin,
            default_optin_state=is_opted_in,
            valid_from=datetime.date(2026, 1, 5),
        )
        # Share.delivery_day and delivery_station_day.delivery_day must match
        # (ShareDelivery.clean) — share one SharesDeliveryDay across both.
        delivery_day = SharesDeliveryDayFactory(day_number=day_number)
        share = ShareFactory(
            year=2026,
            delivery_week=3,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        delivery = ShareDeliveryFactory(
            share=share,
            delivery_station_day=DeliveryStationDayFactory(delivery_day=delivery_day),
            donation_joker_taken=donation_joker_taken,
        )
        # On insert, requires_optin rows are stamped from default_optin_state;
        # plain rows keep the factory value. Force the exact row value either
        # way so the assertion isolates the property logic.
        ShareDelivery.objects.filter(pk=delivery.pk).update(is_opted_in=is_opted_in)
        delivery.refresh_from_db()
        return delivery

    def test_plain_variation_always_billable(self, tenant, tenant_settings):
        # requires_optin=False → billable no matter what is_opted_in says.
        for index, opted in enumerate((True, False)):
            delivery = self._delivery(
                day_number=index,
                requires_optin=False,
                is_opted_in=opted,
                tenant_settings=tenant_settings,
            )
            assert delivery.is_opted_in_for_delivery is True

    def test_onoff_variation_follows_optin(self, tenant, tenant_settings):
        opted_in = self._delivery(
            day_number=0,
            requires_optin=True,
            is_opted_in=True,
            tenant_settings=tenant_settings,
        )
        assert opted_in.is_opted_in_for_delivery is True

        opted_out = self._delivery(
            day_number=1,
            requires_optin=True,
            is_opted_in=False,
            tenant_settings=tenant_settings,
        )
        assert opted_out.is_opted_in_for_delivery is False

    def test_property_agrees_with_delivery_counts_q_except_donation_jokers(
        self, tenant, tenant_settings
    ):
        # The ship rule lives twice: the Python BILLING property
        # (``is_opted_in_for_delivery and not joker_taken``) and the
        # ``delivery_counts_q`` Q-object (PRODUCTION/demand). They classify every
        # row identically EXCEPT the donation joker — the one intended divergence:
        # a donation joker is BILLED (member pays, then donates) but NOT produced
        # (excluded from demand), so the billing property keeps it while
        # delivery_counts_q drops it.
        plain = self._delivery(
            day_number=0,
            requires_optin=False,
            is_opted_in=False,
            tenant_settings=tenant_settings,
        )
        onoff_in = self._delivery(
            day_number=1,
            requires_optin=True,
            is_opted_in=True,
            tenant_settings=tenant_settings,
        )
        onoff_out = self._delivery(
            day_number=2,
            requires_optin=True,
            is_opted_in=False,
            tenant_settings=tenant_settings,
        )
        donation = self._delivery(
            day_number=3,
            requires_optin=False,
            is_opted_in=False,
            tenant_settings=tenant_settings,
            donation_joker_taken=True,
        )

        rows = ShareDelivery.objects.all()
        counts_q_pks = set(
            rows.filter(ShareDelivery.delivery_counts_q()).values_list("pk", flat=True)
        )
        property_pks = {
            d.pk for d in rows if d.is_opted_in_for_delivery and not d.joker_taken
        }

        # Billing keeps the donation joker; production drops it.
        assert donation.pk in property_pks, "a donation joker must stay billed"
        assert donation.pk not in counts_q_pks, "a donation joker must not be produced"
        # The donation joker is the ONLY row where the two rules disagree.
        assert property_pks - counts_q_pks == {donation.pk}
        assert counts_q_pks - property_pks == set()
        # Billed set (property): plain + opted-in + the donation joker;
        # opted-out is not billed.
        assert property_pks == {plain.pk, onoff_in.pk, donation.pk}
        assert onoff_out.pk not in property_pks
