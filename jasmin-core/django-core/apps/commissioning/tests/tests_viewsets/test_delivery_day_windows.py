"""The windows of delivery days and station days and what lies in them, through
the office's endpoints: a station day lies within its delivery day, a successor
starts next week at the earliest, a narrowed station day still holds its
waiting-list entries and imported demand, and a delivery placed or moved by hand
lies on a station day running that week and within its subscription's term.

The clock stands on Monday 2 February 2026 (ISO week 6).
"""

from __future__ import annotations

import datetime
from unittest import mock

import pytest
import time_machine
from django.urls import reverse
from rest_framework import status

from apps.commissioning.errors import (
    ShareDeliveryOutsideSubscriptionTerm,
    ShareDeliveryStationDayNotRunning,
)
from apps.commissioning.models import (
    ExternalShareDemand,
    ShareImportBatch,
    SharesDeliveryDay,
    Subscription,
)
from apps.commissioning.services.delivery_day_windows import (
    refuse_delivery_outside_windows,
)
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)
from apps.commissioning.viewsets.share_delivery_viewsets import ShareDeliveryViewSet

STATION_DAYS = reverse("delivery_station_day-list")


@pytest.fixture(autouse=True)
def _frozen_clock():
    with time_machine.travel(datetime.datetime(2026, 2, 2, 12, 0), tick=False):
        yield


def _station_day_url(station_day):
    return reverse("delivery_station_day-detail", kwargs={"pk": station_day.pk})


def _waiting_list_entry(station_day):
    """An entry from March to June, holding no delivery or reservation."""
    return SubscriptionFactory(
        default_delivery_station_day=station_day,
        valid_from=datetime.date(2026, 3, 2),
        valid_until=datetime.date(2026, 6, 28),
        admin_confirmed=False,
        on_waiting_list=True,
        waiting_list_status=Subscription.WaitingListStatus.PENDING,
        waiting_list_position=1,
    )


@pytest.mark.django_db
class TestStationDayWithinItsDeliveryDay:
    def test_a_station_day_outliving_its_delivery_day_is_refused(
        self, api_client, tenant
    ):
        day = SharesDeliveryDayFactory(
            valid_from=datetime.date(2026, 1, 5), valid_until=datetime.date(2026, 6, 28)
        )
        station = DeliveryStationFactory()
        payload = {
            "delivery_station": str(station.id),
            "delivery_day": str(day.id),
            "valid_from": "2026-03-02",
        }

        open_ended = api_client.post(STATION_DAYS, payload, format="json")
        ending_with_the_day = api_client.post(
            STATION_DAYS, {**payload, "valid_until": "2026-06-28"}, format="json"
        )

        assert open_ended.status_code == status.HTTP_409_CONFLICT
        assert open_ended.data["code"] == "delivery_station_day.outlives_delivery_day"
        assert ending_with_the_day.status_code == status.HTTP_201_CREATED

    def test_extending_a_station_day_past_its_delivery_day_is_refused(
        self, api_client, tenant
    ):
        day = SharesDeliveryDayFactory(
            valid_from=datetime.date(2026, 1, 5), valid_until=datetime.date(2026, 6, 28)
        )
        station_day = DeliveryStationDayFactory(
            delivery_day=day,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 5, 31),
        )

        resp = api_client.patch(
            _station_day_url(station_day), {"valid_until": "2026-07-05"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.outlives_delivery_day"

    def test_moving_a_station_day_past_its_delivery_days_end_is_refused(
        self, api_client, tenant
    ):
        day = SharesDeliveryDayFactory(
            valid_from=datetime.date(2026, 1, 5), valid_until=datetime.date(2026, 6, 28)
        )
        station_day = DeliveryStationDayFactory(
            delivery_day=day,
            valid_from=datetime.date(2026, 3, 2),
            valid_until=datetime.date(2026, 5, 31),
        )

        resp = api_client.patch(
            _station_day_url(station_day),
            {"valid_from": "2026-07-06", "valid_until": "2026-07-12"},
            format="json",
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.outlives_delivery_day"


@pytest.mark.django_db
class TestSuccessorStartsNextWeek:
    def test_a_station_day_successor_starting_this_week_is_refused(
        self, api_client, tenant
    ):
        current = DeliveryStationDayFactory(valid_from=datetime.date(2026, 1, 5))
        payload = {
            "delivery_station": str(current.delivery_station_id),
            "delivery_day": str(current.delivery_day_id),
        }

        this_week = api_client.post(
            STATION_DAYS, {**payload, "valid_from": "2026-02-02"}, format="json"
        )
        current.refresh_from_db()
        assert this_week.status_code == status.HTTP_409_CONFLICT
        assert this_week.data["code"] == "time_bound.successor_starts_this_week"
        assert current.valid_until is None

        next_week = api_client.post(
            STATION_DAYS, {**payload, "valid_from": "2026-02-09"}, format="json"
        )
        current.refresh_from_db()
        assert next_week.status_code == status.HTTP_201_CREATED, next_week.data
        assert current.valid_until == datetime.date(2026, 2, 8)

    def test_a_delivery_day_successor_starting_this_week_is_refused(
        self, api_client, tenant
    ):
        current = SharesDeliveryDayFactory(
            day_number=3, valid_from=datetime.date(2026, 1, 5)
        )

        resp = api_client.post(
            reverse("share_delivery_day-list"),
            {"day_number": 3, "valid_from": "2026-02-02"},
            format="json",
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "time_bound.successor_starts_this_week"
        assert SharesDeliveryDay.objects.filter(day_number=3).count() == 1
        current.refresh_from_db()
        assert current.valid_until is None


@pytest.mark.django_db
class TestNarrowedStationDayHoldsWhatLiesInIt:
    def test_closing_under_a_waiting_list_entry_is_refused(self, api_client, tenant):
        station_day = DeliveryStationDayFactory(valid_from=datetime.date(2026, 1, 5))
        _waiting_list_entry(station_day)

        resp = api_client.patch(
            _station_day_url(station_day), {"valid_until": "2026-04-26"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.shortening_strands_children"
        station_day.refresh_from_db()
        assert station_day.valid_until is None

    @pytest.mark.parametrize(
        "is_estimate, expected",
        [(False, 409), (True, 200)],
        ids=["uploaded", "estimated"],
    )
    def test_closing_past_uploaded_demand_is_refused(
        self, api_client, tenant, is_estimate, expected
    ):
        """An estimate is replaced by its week's next upload, so it holds the
        station day back no more."""
        station_day = DeliveryStationDayFactory(valid_from=datetime.date(2026, 1, 5))
        ExternalShareDemand.objects.create(
            batch=ShareImportBatch.objects.create(
                year=2026,
                delivery_week=20,
                file_checksum="0" * 64,
                original_filename="demand.csv",
                status=ShareImportBatch.STATUS_APPLIED,
            ),
            year=2026,
            delivery_week=20,
            delivery_station_day=station_day,
            share_type_variation=ShareTypeVariationFactory(),
            quantity=4,
            is_estimate=is_estimate,
        )

        resp = api_client.patch(
            _station_day_url(station_day), {"valid_until": "2026-04-26"}, format="json"
        )

        assert resp.status_code == expected

    def test_a_declined_offer_holds_no_station_day_back(self, api_client, tenant):
        station_day = DeliveryStationDayFactory(valid_from=datetime.date(2026, 1, 5))
        entry = _waiting_list_entry(station_day)
        Subscription.objects.filter(pk=entry.pk).update(
            on_waiting_list=False,
            waiting_list_status=Subscription.WaitingListStatus.DECLINED,
        )

        resp = api_client.patch(
            _station_day_url(station_day), {"valid_until": "2026-04-26"}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK, resp.data

    def test_a_later_start_past_a_waiting_list_entry_is_refused(
        self, api_client, tenant
    ):
        station_day = DeliveryStationDayFactory(valid_from=datetime.date(2026, 1, 5))
        _waiting_list_entry(station_day)

        resp = api_client.patch(
            _station_day_url(station_day), {"valid_from": "2026-03-09"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.start_move_strands_children"

    def test_closing_counts_the_entries_on_its_predecessor(self, api_client, tenant):
        """A station day's successor covers the terms of the subscriptions that
        still name its predecessor."""
        before = DeliveryStationDayFactory(
            valid_from=datetime.date(2026, 1, 5), valid_until=datetime.date(2026, 2, 8)
        )
        successor = DeliveryStationDayFactory(
            delivery_station=before.delivery_station,
            delivery_day=before.delivery_day,
            valid_from=datetime.date(2026, 2, 9),
        )
        _waiting_list_entry(before)

        resp = api_client.patch(
            _station_day_url(successor), {"valid_until": "2026-04-26"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.shortening_strands_children"


@pytest.mark.django_db
class TestDeliveriesPlacedByHand:
    def test_creating_a_delivery_on_a_station_day_not_running_that_week_is_refused(
        self, tenant
    ):
        """At the ``perform_create`` boundary, as the capacity tests drive it:
        the write serializer's nested fields make a plain POST impractical."""
        day = SharesDeliveryDayFactory(day_number=4)
        ended = DeliveryStationDayFactory(
            delivery_day=day, valid_until=datetime.date(2026, 3, 29)
        )
        serializer = mock.MagicMock()
        serializer.validated_data = {
            "share": ShareFactory(year=2026, delivery_week=15, delivery_day=day),
            "delivery_station_day": ended,
        }

        with pytest.raises(ShareDeliveryStationDayNotRunning):
            ShareDeliveryViewSet().perform_create(serializer)
        serializer.save.assert_not_called()

    def test_moving_a_delivery_to_a_station_day_not_running_that_week_is_refused(
        self, api_client, tenant
    ):
        day = SharesDeliveryDayFactory(day_number=4)
        running = DeliveryStationDayFactory(delivery_day=day)
        ended = DeliveryStationDayFactory(
            delivery_day=day, valid_until=datetime.date(2026, 3, 29)
        )
        variation = ShareTypeVariationFactory()
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=day,
            share_type_variation=variation,
        )
        delivery = ShareDeliveryFactory(
            share=share,
            delivery_station_day=running,
            subscription=SubscriptionFactory(
                share_type_variation=variation, default_delivery_station_day=running
            ),
        )

        resp = api_client.patch(
            reverse("share_delivery-detail", args=[delivery.pk]),
            {"delivery_station_day": ended.id},
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "share_delivery.station_day_not_running"
        delivery.refresh_from_db()
        assert delivery.delivery_station_day_id == running.id

    @pytest.mark.parametrize("changed_day_number, refused", [(None, False), (3, True)])
    def test_the_term_is_judged_on_the_day_the_share_is_delivered(
        self, tenant, changed_day_number, refused
    ):
        """A member exit ends the term on Wednesday 8 April; the share is
        delivered on Tuesday, or on the Thursday it was moved to."""
        day = SharesDeliveryDayFactory(day_number=1)
        subscription = SubscriptionFactory(valid_from=datetime.date(2026, 3, 2))
        Subscription.objects.filter(pk=subscription.pk).update(
            cancelled_effective_at=datetime.date(2026, 4, 8)
        )
        subscription.refresh_from_db()
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=day,
            changed_day_number=changed_day_number,
        )

        if refused:
            with pytest.raises(ShareDeliveryOutsideSubscriptionTerm):
                refuse_delivery_outside_windows(None, share, subscription)
        else:
            refuse_delivery_outside_windows(None, share, subscription)

    def test_moving_a_delivery_out_of_its_subscriptions_term_is_refused(
        self, api_client, tenant
    ):
        day = SharesDeliveryDayFactory(day_number=4)
        station_day = DeliveryStationDayFactory(delivery_day=day)
        variation = ShareTypeVariationFactory()
        subscription = SubscriptionFactory(
            share_type_variation=variation,
            default_delivery_station_day=station_day,
            valid_from=datetime.date(2026, 3, 2),
            valid_until=datetime.date(2026, 6, 28),
        )
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            delivery_day=day,
            share_type_variation=variation,
        )
        later = ShareFactory(
            year=2026,
            delivery_week=30,
            delivery_day=day,
            share_type_variation=variation,
        )
        delivery = ShareDeliveryFactory(
            share=share, delivery_station_day=station_day, subscription=subscription
        )

        resp = api_client.patch(
            reverse("share_delivery-detail", args=[delivery.pk]),
            {"share": later.id},
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "share_delivery.outside_subscription_term"
        delivery.refresh_from_db()
        assert delivery.share_id == share.id

    def test_a_move_to_another_weekday_and_week_out_of_the_term_is_refused(
        self, api_client, tenant
    ):
        thursday = SharesDeliveryDayFactory(day_number=4)
        station_day = DeliveryStationDayFactory(delivery_day=thursday)
        tuesday_station_day = DeliveryStationDayFactory(
            delivery_station=station_day.delivery_station,
            delivery_day=SharesDeliveryDayFactory(day_number=1),
        )
        variation = ShareTypeVariationFactory()
        delivery = ShareDeliveryFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=15,
                delivery_day=thursday,
                share_type_variation=variation,
            ),
            delivery_station_day=station_day,
            subscription=SubscriptionFactory(
                share_type_variation=variation,
                default_delivery_station_day=station_day,
                valid_from=datetime.date(2026, 3, 2),
                valid_until=datetime.date(2026, 6, 28),
            ),
        )
        later = ShareFactory(
            year=2026,
            delivery_week=30,
            delivery_day=thursday,
            share_type_variation=variation,
        )

        resp = api_client.patch(
            reverse("share_delivery-detail", args=[delivery.pk]),
            {"delivery_station_day": tuesday_station_day.id, "share": later.id},
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "share_delivery.outside_subscription_term"
