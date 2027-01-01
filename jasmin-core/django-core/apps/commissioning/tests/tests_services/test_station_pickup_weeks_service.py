"""The pickup list of a delivery station over several weeks."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.commissioning.models import Share, VirtualVariationComponent
from apps.commissioning.services.station_pickup_weeks_service import (
    StationPickupWeeksService,
)
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    MemberFactory,
    ShareDeliveryFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    ShareTypeVariationTargetWeightFactory,
    SubscriptionFactory,
)

_YEAR = 2026
_DAY = 2
_WEEKS = [(_YEAR, 15), (_YEAR, 16), (_YEAR, 17)]


def _variation(size, size_name=""):
    return ShareTypeVariationFactory(
        share_type=ShareTypeFactory(
            share_option="HARVEST_SHARE", is_additional_share_type=False
        ),
        size=size,
        size_name=size_name,
    )


def _subscribe(name, variation, station_day, member=None):
    first_name, last_name = name.split()
    return SubscriptionFactory(
        member=member or MemberFactory(first_name=first_name, last_name=last_name),
        share_type_variation=variation,
        quantity=1,
        default_delivery_station_day=station_day,
    )


def _deliver(subscription, station_day, week, **flags):
    ShareDeliveryFactory(
        share=Share.objects.get_or_create(
            year=_YEAR,
            delivery_week=week,
            delivery_day=station_day.delivery_day,
            share_type_variation=subscription.share_type_variation,
        )[0],
        delivery_station_day=station_day,
        subscription=subscription,
        **flags,
    )


def _statuses(result):
    return {
        row["name"]: [week["status"] for week in row["weeks"]] for row in result["rows"]
    }


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestGetStationMemberWeeks:
    @pytest.fixture()
    def station_day(self, tenant):
        return DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=_DAY)
        )

    def _weeks(self, station_day):
        return StationPickupWeeksService.get_station_member_weeks(
            weeks=_WEEKS,
            day_number=_DAY,
            delivery_station=station_day.delivery_station_id,
        )

    def test_keeps_a_member_on_the_list_in_a_week_they_take_a_joker(self, station_day):
        anna = _subscribe("Anna Acker", _variation("M"), station_day)
        _deliver(anna, station_day, 15)
        _deliver(anna, station_day, 16, joker_taken=True)
        _deliver(anna, station_day, 17)

        assert _statuses(self._weeks(station_day)) == {
            "Anna Acker": ["collects", "joker", "collects"]
        }

    def test_tells_a_donated_box_and_a_week_without_one(self, station_day):
        ben = _subscribe("Ben Beet", _variation("S"), station_day)
        _deliver(ben, station_day, 16)
        _deliver(ben, station_day, 17, donation_joker_taken=True)

        assert _statuses(self._weeks(station_day)) == {
            "Ben Beet": ["none", "collects", "donation_joker"]
        }

    def test_gives_each_week_the_member_s_boxes_by_combination(self, station_day):
        small = _subscribe("Clara Kohl", _variation("S"), station_day)
        medium = _subscribe(
            "Clara Kohl", _variation("M"), station_day, member=small.member
        )
        _deliver(small, station_day, 15)
        _deliver(medium, station_day, 16)

        result = self._weeks(station_day)

        key_of = {column["base_size"]: column["key"] for column in result["columns"]}
        assert [row["weeks"] for row in result["rows"]] == [
            [
                {"status": "collects", "boxes": {key_of["S"]: 1}},
                {"status": "collects", "boxes": {key_of["M"]: 1}},
                {"status": "none", "boxes": {}},
            ],
        ]

    def test_a_box_collected_wins_over_one_skipped_in_the_same_week(self, station_day):
        collected = _subscribe("Dora Dill", _variation("S"), station_day)
        skipped = _subscribe(
            "Dora Dill", _variation("M"), station_day, member=collected.member
        )
        _deliver(collected, station_day, 15)
        _deliver(skipped, station_day, 15, joker_taken=True)

        result = self._weeks(station_day)

        key_of = {column["base_size"]: column["key"] for column in result["columns"]}
        assert result["rows"][0]["weeks"][0] == {
            "status": "collects",
            "boxes": {key_of["S"]: 1},
        }

    def test_reads_many_weeks_in_as_many_queries_as_one(self, station_day):
        variation = _variation("M")
        weeks = [(_YEAR, week) for week in range(15, 26)]
        for name in ("Emil Erbse", "Frida Fenchel"):
            subscription = _subscribe(name, variation, station_day)
            for _year, week in weeks:
                _deliver(subscription, station_day, week, joker_taken=week % 3 == 0)

        def queries_for(some_weeks):
            with CaptureQueriesContext(connection) as context:
                StationPickupWeeksService.get_station_member_weeks(
                    weeks=some_weeks,
                    day_number=_DAY,
                    delivery_station=station_day.delivery_station_id,
                )
            return len(context.captured_queries)

        assert queries_for(weeks) == queries_for(weeks[:1])

    def test_packs_a_virtual_size_as_its_physical_sizes_in_every_week(
        self, station_day
    ):
        veggie, fruit = _variation("M"), _variation("S")
        for physical, weight in ((veggie, "3.0"), (fruit, "1.0")):
            ShareTypeVariationTargetWeightFactory(
                share_type_variation=physical, target_weight=Decimal(weight)
            )
        virtual = ShareTypeVariationFactory(
            share_type=ShareTypeFactory(
                share_option="HARVEST_SHARE_FRUIT", is_additional_share_type=False
            ),
            variation_type="virtual",
            size="L",
        )
        for physical, quantity in ((veggie, "1"), (fruit, "2")):
            VirtualVariationComponent.objects.create(
                virtual_variation=virtual,
                physical_variation=physical,
                quantity=Decimal(quantity),
            )
        mixed = _subscribe("Gerda Gurke", virtual, station_day)
        _deliver(mixed, station_day, 15)
        _deliver(mixed, station_day, 17)

        result = self._weeks(station_day)

        assert {column["base_variation_id"] for column in result["columns"]} == {
            veggie.pk,
            fruit.pk,
        }
        weeks = result["rows"][0]["weeks"]
        assert [sum(week["boxes"].values()) for week in weeks] == [3, 0, 3]

    def test_lists_the_members_by_name_and_leaves_out_other_stations(self, station_day):
        variation = _variation("M")
        other_station_day = DeliveryStationDayFactory(
            delivery_day=station_day.delivery_day
        )
        for name in ("Zora Zwiebel", "Änne Apfel"):
            _deliver(_subscribe(name, variation, station_day), station_day, 15)
        _deliver(
            _subscribe("Otto Other", variation, other_station_day),
            other_station_day,
            15,
        )

        result = self._weeks(station_day)

        assert [row["name"] for row in result["rows"]] == [
            "Änne Apfel",
            "Zora Zwiebel",
        ]
        assert result["weeks"] == [
            {"year": year, "delivery_week": week} for year, week in _WEEKS
        ]


@pytest.mark.django_db
class TestStationPickupWeeksEndpoint:
    URL = reverse("packing_list-station-pickup-weeks")

    def test_runs_the_weeks_on_into_the_next_year(self, tenant, api_client):
        station_day = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=_DAY)
        )

        response = api_client.get(
            self.URL,
            {
                "year": 2026,
                "delivery_week": 52,
                "num_weeks": 3,
                "day_number": _DAY,
                "delivery_station": station_day.delivery_station_id,
            },
        )

        assert response.status_code == 200
        assert response.json() == {
            "weeks": [
                {"year": 2026, "delivery_week": 52},
                {"year": 2026, "delivery_week": 53},
                {"year": 2027, "delivery_week": 1},
            ],
            "columns": [],
            "rows": [],
        }

    @pytest.mark.usefixtures("clock_in_factory_week")
    @pytest.mark.parametrize("size_name", ["", "Familienkiste"])
    def test_a_column_carries_its_size_name(self, tenant, api_client, size_name):
        station_day = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=_DAY)
        )
        variation = _variation("M", size_name=size_name)
        _deliver(_subscribe("Gina Gurke", variation, station_day), station_day, 15)

        response = api_client.get(
            self.URL,
            {
                "year": _YEAR,
                "delivery_week": 15,
                "num_weeks": 1,
                "day_number": _DAY,
                "delivery_station": station_day.delivery_station_id,
            },
        )

        assert response.status_code == 200
        [column] = response.json()["columns"]
        assert (column["base_size"], column["base_size_name"]) == ("M", size_name)

    def test_refuses_a_request_without_a_number_of_weeks(self, tenant, api_client):
        station_day = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=_DAY)
        )

        response = api_client.get(
            self.URL,
            {
                "year": 2026,
                "delivery_week": 15,
                "day_number": _DAY,
                "delivery_station": station_day.delivery_station_id,
            },
        )

        assert response.status_code == 400
