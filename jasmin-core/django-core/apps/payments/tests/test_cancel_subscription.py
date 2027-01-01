"""Regression tests for ``SubscriptionService.cancel_subscription`` —
the rule that locked ChargeSchedule rows (ISSUED/PAID/FAILED/WAIVED)
must NEVER be touched, while PLANNED rows past the new end-date go away.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
import time_machine

from apps.commissioning.services.subscription_emails import cancel_and_notify
from apps.commissioning.services.subscription_service import SubscriptionService
from apps.commissioning.tests.factories import SubscriptionFactory
from apps.payments.constants import ChargeStatus
from apps.payments.models import ChargeSchedule
from apps.payments.services import ChargeScheduleService


def _make_charge(member, subscription, *, due_date, status=ChargeStatus.PLANNED):
    c = ChargeSchedule.objects.create(
        member=member,
        subscription=subscription,
        period_start=due_date,
        period_end=due_date + datetime.timedelta(days=27),
        due_date=due_date,
        expected_amount=Decimal("10"),
        currency="EUR",
        description=f"charge {due_date.isoformat()}",
        status=ChargeStatus.PLANNED,
    )
    if status != ChargeStatus.PLANNED:
        c.status = status
        c.save(allow_immutable_change=True)
    return c


@pytest.mark.django_db
class TestCancelSubscriptionPreservesLockedCharges:
    # Freeze "today" before the hardcoded 2026-06-28 Sunday effective date so
    # the cancel_subscription next-Sunday guard stays satisfied regardless of
    # the real wall-clock date (these dates are otherwise time-fragile).
    @time_machine.travel("2026-06-01")
    def test_planned_after_effective_date_deleted(
        self,
        tenant,
        tenant_settings,
        billing_profile,
        member,
        subscription,
        user,
    ):
        # Confirm the subscription so cancel is allowed.
        subscription.admin_confirmed = True
        subscription.save()

        keep = _make_charge(member, subscription, due_date=datetime.date(2026, 2, 1))
        drop = _make_charge(member, subscription, due_date=datetime.date(2026, 8, 1))

        # ``valid_until`` must land on a Sunday (TimeBoundMixin week boundary).
        SubscriptionService().cancel_subscription(
            subscription,
            cancelled_by=user,
            effective_at=datetime.date(2026, 6, 28),
        )

        # The future PLANNED row must be gone (either via direct delete or
        # via the schedule regen that runs at the end of cancel).
        assert not ChargeSchedule.objects.filter(pk=drop.pk).exists()
        # No PLANNED charge may remain for a period strictly after the
        # cancellation date — that's the security invariant.
        assert not ChargeSchedule.objects.filter(
            subscription=subscription,
            status=ChargeStatus.PLANNED,
            due_date__gt=datetime.date(2026, 6, 28),
        ).exists()
        # ``keep`` was a hand-inserted PLANNED row; regenerate_for_subscription
        # wipes all PLANNED rows and rebuilds from the schedule, so we don't
        # assert on its survival here — just on the post-condition above.
        del keep

    @time_machine.travel("2026-06-01")
    def test_locked_after_effective_date_preserved(
        self,
        tenant,
        tenant_settings,
        billing_profile,
        member,
        subscription,
        user,
    ):
        subscription.admin_confirmed = True
        subscription.save()

        # An already-issued charge in the future (e.g. SEPA mandate already
        # collected). Cancellation must not delete or refund it from here —
        # that's a separate financial operation.
        locked = _make_charge(
            member,
            subscription,
            due_date=datetime.date(2026, 8, 1),
            status=ChargeStatus.ISSUED,
        )

        SubscriptionService().cancel_subscription(
            subscription,
            cancelled_by=user,
            effective_at=datetime.date(2026, 6, 28),
        )

        locked.refresh_from_db()
        assert locked.status == ChargeStatus.ISSUED

    @time_machine.travel("2025-12-01")
    def test_a_subscription_withdrawn_before_its_start_plans_nothing_to_collect(
        self,
        tenant,
        tenant_settings,
        billing_profile,
        subscription,
        user,
    ):
        subscription.admin_confirmed = True
        subscription.save()
        _make_charge(
            subscription.member, subscription, due_date=datetime.date(2026, 2, 1)
        )
        to_collect = ChargeSchedule.objects.filter(
            subscription=subscription,
            status=ChargeStatus.PLANNED,
            expected_amount__gt=Decimal("0"),
        )
        assert to_collect.exists()

        SubscriptionService().cancel_subscription(
            subscription,
            cancelled_by=user,
            effective_at=subscription.valid_from - datetime.timedelta(days=1),
        )

        # The periods stay as rows of 0.00, which no billing run collects.
        assert not to_collect.exists()

    @time_machine.travel("2026-06-01")
    def test_a_renewal_withdrawn_with_its_term_keeps_only_issued_charges(
        self,
        tenant,
        tenant_settings,
        billing_profile,
        subscription,
        user,
    ):
        member = subscription.member
        subscription.admin_confirmed = True
        subscription.save()
        renewal = SubscriptionFactory(
            member=member,
            share_type_variation=subscription.share_type_variation,
            default_delivery_station_day=subscription.default_delivery_station_day,
            payment_cycle=subscription.payment_cycle,
            previous_subscription=subscription,
            valid_from=datetime.date(2026, 12, 28),
            valid_until=datetime.date(2027, 12, 26),
            price_per_delivery=Decimal("10.00"),
            admin_confirmed=True,
        )
        _make_charge(member, renewal, due_date=datetime.date(2027, 2, 1))
        issued = _make_charge(
            member,
            renewal,
            due_date=datetime.date(2027, 3, 1),
            status=ChargeStatus.ISSUED,
        )
        to_collect = ChargeSchedule.objects.filter(
            subscription=renewal,
            status=ChargeStatus.PLANNED,
            expected_amount__gt=Decimal("0"),
        )
        assert to_collect.exists()

        cancel_and_notify(
            subscription,
            cancelled_by=user,
            effective_at=datetime.date(2026, 6, 28),
            cancel_renewal=True,
        )

        assert not to_collect.exists()
        issued.refresh_from_db()
        assert issued.status == ChargeStatus.ISSUED


@pytest.mark.django_db
class TestRegenerateForSubscriptionIdempotent:
    def test_running_twice_yields_same_state(
        self,
        tenant,
        tenant_settings,
        billing_profile,
        member,
        subscription,
    ):
        ChargeScheduleService.regenerate_for_subscription(subscription)
        first = sorted(
            ChargeSchedule.objects.filter(subscription=subscription).values_list(
                "due_date", "expected_amount"
            )
        )

        ChargeScheduleService.regenerate_for_subscription(subscription)
        second = sorted(
            ChargeSchedule.objects.filter(subscription=subscription).values_list(
                "due_date", "expected_amount"
            )
        )

        assert first == second
