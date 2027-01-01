"""The charges after a delivery and all following ones move to another weekday."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from django.urls import reverse
from rest_framework import status

from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    PaymentCycleFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)
from apps.payments.models import ChargeSchedule
from apps.payments.services import ChargeScheduleService


@pytest.mark.django_db
def test_a_box_that_changes_the_billing_period_is_charged_in_the_new_one(
    api_client, tenant, tenant_settings, member
):
    """Friday of week 19 is 2026-05-08, in the period from 05-05; its Monday is
    05-04, the last day of the one before."""
    friday = SharesDeliveryDayFactory(day_number=4)
    monday = SharesDeliveryDayFactory(day_number=0)
    variation = ShareTypeVariationFactory()
    subscription = SubscriptionFactory(
        member=member,
        share_type_variation=variation,
        valid_from=datetime.date(2026, 1, 5),
        valid_until=datetime.date(2026, 12, 27),
        price_per_delivery=Decimal("10.00"),
        quantity=1,
        payment_cycle=PaymentCycleFactory(choice="MONTHLY"),
        default_delivery_station_day=DeliveryStationDayFactory(delivery_day=friday),
    )
    deliveries = [
        ShareDeliveryFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=week,
                delivery_day=friday,
                share_type_variation=variation,
            ),
            delivery_station_day=subscription.default_delivery_station_day,
            subscription=subscription,
        )
        for week in range(15, 21)
    ]
    ChargeScheduleService.regenerate_for_subscription(subscription)

    def amounts():
        return [
            ChargeSchedule.objects.get(
                subscription=subscription, period_start=start
            ).expected_amount
            for start in (datetime.date(2026, 4, 5), datetime.date(2026, 5, 5))
        ]

    assert amounts() == [Decimal("40.00"), Decimal("20.00")]

    resp = api_client.patch(
        reverse("share_delivery-detail", args=[deliveries[0].pk]),
        {
            "delivery_station_day": DeliveryStationDayFactory(delivery_day=monday).pk,
            "apply_to_future": True,
        },
        format="json",
    )

    assert resp.status_code == status.HTTP_200_OK, resp.data
    assert amounts() == [Decimal("50.00"), Decimal("10.00")]
