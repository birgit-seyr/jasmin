"""The office moves a delivery and all following ones to another station while
the subscription's renewal exists already: an unconfirmed renewal moves along
with the places it holds, any other one stays and the answer names it.

The term runs through 2026 and its renewal through the 13 weeks from Monday
2027-01-04 on. Both deliver on Wednesdays.
"""

from __future__ import annotations

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from apps.commissioning.models import CapacityReservation, Subscription
from apps.commissioning.services import CapacityReservationService
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)

TERM_END = datetime.date(2027, 1, 3)
NEXT_TERM = {
    "valid_from": datetime.date(2027, 1, 4),
    "valid_until": datetime.date(2027, 4, 4),
}
NEXT_TERM_WEEKS = 13


class _Renewed:
    """A subscription at the old station with a delivery in week 16 and a
    renewal draft that holds its places there."""

    def __init__(self, **renewal_fields):
        self.day = SharesDeliveryDayFactory()
        self.old = self.station_day("Old")
        variation = ShareTypeVariationFactory()
        self.subscription = SubscriptionFactory(
            share_type_variation=variation, default_delivery_station_day=self.old
        )
        self.delivery = ShareDeliveryFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=16,
                delivery_day=self.day,
                share_type_variation=variation,
            ),
            subscription=self.subscription,
            delivery_station_day=self.old,
        )
        self.renewal = SubscriptionFactory(
            **{
                "member": self.subscription.member,
                "share_type_variation": variation,
                "default_delivery_station_day": self.old,
                "previous_subscription": self.subscription,
                **NEXT_TERM,
                **renewal_fields,
            }
        )
        CapacityReservationService.reserve_for_subscription(self.renewal)

    def station_day(self, short_name, **fields):
        return DeliveryStationDayFactory(
            delivery_day=self.day,
            delivery_station=DeliveryStationFactory(short_name=short_name),
            **fields,
        )

    def move(self, api_client, station_day, *, apply_to_future=True):
        """Move the delivery; returns what the answer says about the renewal."""
        response = api_client.patch(
            reverse("share_delivery-detail", args=[self.delivery.pk]),
            {
                "delivery_station_day": station_day.pk,
                "apply_to_future": apply_to_future,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK, response.data
        return response.json()["renewal_kept_station"]

    def assert_renewal_at(self, station_day):
        self.renewal.refresh_from_db()
        assert self.renewal.default_delivery_station_day_id == station_day.pk
        holds = CapacityReservation.objects.filter(subscription=self.renewal)
        held_at = list(holds.values_list("delivery_station_day", flat=True))
        assert held_at == [station_day.pk] * NEXT_TERM_WEEKS


def _kept_at(short_name) -> dict:
    return {
        "valid_from": "2027-01-04",
        "delivery_station_name": short_name,
        "delivery_day_number": 2,
    }


@pytest.mark.django_db
class TestRenewalFollowsAStationMove:
    def test_a_draft_moves_with_the_places_it_holds(self, api_client, tenant):
        renewed = _Renewed()
        new = renewed.station_day("New", capacity=1)

        assert renewed.move(api_client, new) is None

        renewed.assert_renewal_at(new)
        renewed.subscription.refresh_from_db()
        assert renewed.subscription.default_delivery_station_day_id == new.pk

    def test_a_draft_takes_the_station_day_of_its_own_term(self, api_client, tenant):
        renewed = _Renewed()
        new = renewed.station_day("New", valid_until=TERM_END)
        successor = DeliveryStationDayFactory(
            delivery_day=renewed.day,
            delivery_station=new.delivery_station,
            valid_from=NEXT_TERM["valid_from"],
        )

        assert renewed.move(api_client, new) is None

        renewed.assert_renewal_at(successor)

    def test_a_draft_stays_where_the_new_station_is_full(self, api_client, tenant):
        renewed = _Renewed()
        new = renewed.station_day("New", capacity=1)
        occupier = SubscriptionFactory(default_delivery_station_day=new, **NEXT_TERM)
        CapacityReservationService.reserve_for_subscription(occupier)

        assert renewed.move(api_client, new) == _kept_at("Old")

        renewed.assert_renewal_at(renewed.old)
        renewed.delivery.refresh_from_db()
        assert renewed.delivery.delivery_station_day_id == new.pk

    @pytest.mark.parametrize("last_day", [TERM_END, datetime.date(2027, 2, 28)])
    def test_a_draft_stays_where_the_new_station_ends_before_its_term(
        self, api_client, tenant, last_day
    ):
        renewed = _Renewed()
        new = renewed.station_day("New", valid_until=last_day)

        assert renewed.move(api_client, new) == _kept_at("Old")

        renewed.assert_renewal_at(renewed.old)

    def test_a_confirmed_renewal_stays(self, api_client, tenant):
        renewed = _Renewed()
        Subscription.objects.filter(pk=renewed.renewal.pk).update(admin_confirmed=True)

        assert renewed.move(api_client, renewed.station_day("New")) == _kept_at("Old")

        renewed.assert_renewal_at(renewed.old)

    def test_a_draft_the_office_gave_a_third_station_stays_there(
        self, api_client, tenant
    ):
        renewed = _Renewed()
        third = renewed.station_day("Third")
        renewed.renewal.default_delivery_station_day = third
        renewed.renewal.save()
        CapacityReservationService.reserve_for_subscription(renewed.renewal)

        assert renewed.move(api_client, renewed.station_day("New")) == _kept_at("Third")

        renewed.assert_renewal_at(third)

    def test_a_renewal_at_the_new_station_already_needs_no_word(
        self, api_client, tenant
    ):
        renewed = _Renewed()
        new = renewed.station_day("New")
        Subscription.objects.filter(pk=renewed.renewal.pk).update(
            default_delivery_station_day=new, admin_confirmed=True
        )

        assert renewed.move(api_client, new) is None

    @pytest.mark.parametrize("decided", ["admin_rejected_at", "cancelled_at"])
    def test_a_renewal_that_never_runs_is_left_alone(self, api_client, tenant, decided):
        renewed = _Renewed()
        Subscription.objects.filter(pk=renewed.renewal.pk).update(
            **{decided: timezone.now()}
        )

        assert renewed.move(api_client, renewed.station_day("New")) is None

        renewed.renewal.refresh_from_db()
        assert renewed.renewal.default_delivery_station_day_id == renewed.old.pk

    def test_moving_one_delivery_leaves_the_renewal(self, api_client, tenant):
        renewed = _Renewed()
        new = renewed.station_day("New")

        assert renewed.move(api_client, new, apply_to_future=False) is None

        renewed.assert_renewal_at(renewed.old)
