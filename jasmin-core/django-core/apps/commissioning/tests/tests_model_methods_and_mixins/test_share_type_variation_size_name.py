"""A share size's name: each variation row may carry one, people see it in
place of the size code wherever the size is shown, and a row without one
reads exactly as before."""

from __future__ import annotations

import datetime

import pytest
from django.db import connection
from django.urls import reverse
from rest_framework import status

from apps.commissioning.models import ShareTypeVariation, Subscription
from apps.commissioning.serializers import (
    ShareDeliverySerializer,
    SubscriptionSerializer,
)
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)
from apps.commissioning.utils import share_type_variation_amounts
from apps.commissioning.utils.size_label import size_label_expression
from apps.commissioning.views.delivery_views import DeliveryStationsToursOverviewView

NAME = "Familienkiste"


@pytest.fixture(autouse=True)
def _in_factory_week(clock_in_factory_week):
    yield


def _vegetables():
    # The factory hands back a harvest share that is already there, whatever its
    # name.
    share_type = ShareTypeFactory(share_option="HARVEST_SHARE")
    share_type.name = "Gemüse"
    share_type.save(update_fields=["name"])
    return share_type


def _unnamed_and_named_subscriptions():
    share_type = _vegetables()
    station_day = DeliveryStationDayFactory()
    return tuple(
        SubscriptionFactory(
            share_type_variation=ShareTypeVariationFactory(
                share_type=share_type, size=size, size_name=size_name
            ),
            default_delivery_station_day=station_day,
        )
        for size, size_name in (("S", ""), ("M", NAME))
    )


def _delivery(variation, station_day=None):
    station_day = station_day or DeliveryStationDayFactory()
    subscription = SubscriptionFactory(
        share_type_variation=variation, default_delivery_station_day=station_day
    )
    share = ShareFactory(
        year=2026,
        delivery_day=station_day.delivery_day,
        share_type_variation=variation,
    )
    return ShareDeliveryFactory(
        share=share, subscription=subscription, delivery_station_day=station_day
    )


@pytest.mark.django_db
class TestTheField:
    def test_a_row_without_a_name_reads_as_its_size(self, tenant):
        variation = ShareTypeVariationFactory(share_type=_vegetables(), size="XL")

        assert variation.size_name == ""
        assert variation.size_label == "XL"
        assert str(variation) == "Gemüse Xl (physical)"

    def test_a_named_row_reads_as_its_name(self, tenant):
        variation = ShareTypeVariationFactory(
            share_type=_vegetables(), size="XL", size_name=NAME
        )

        assert variation.size_label == NAME
        assert str(variation) == f"Gemüse {NAME} (physical)"

    def test_the_database_fills_in_an_empty_name(self, tenant):
        """An insert that leaves the column out, as an older release would."""
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_default, is_nullable FROM information_schema.columns "
                "WHERE table_schema = current_schema() "
                "AND table_name = 'commissioning_sharetypevariation' "
                "AND column_name = 'size_name'"
            )
            column_default, is_nullable = cursor.fetchone()

        assert column_default.startswith("''")
        assert is_nullable == "NO"

    def test_the_query_expression_reads_like_the_property(self, tenant):
        unnamed, named = _unnamed_and_named_subscriptions()

        labels = dict(
            Subscription.objects.filter(pk__in=[unnamed.pk, named.pk])
            .annotate(label=size_label_expression("share_type_variation"))
            .values_list("pk", "label")
        )

        assert labels == {unnamed.pk: "S", named.pk: NAME}


@pytest.mark.django_db
class TestTheSizesEndpoint:
    URL = reverse("share_type_variation-list")

    def _create(self, api_client, share_type, **fields):
        return api_client.post(
            self.URL,
            {
                "share_type": share_type.pk,
                "size": "M",
                "valid_from": share_type.valid_from.isoformat(),
                **fields,
            },
            format="json",
        )

    def test_takes_a_name_on_create_and_on_update(self, api_client, tenant):
        share_type = _vegetables()

        created = self._create(api_client, share_type, size_name=NAME)

        assert created.status_code == status.HTTP_201_CREATED, created.data
        assert created.data["size_name"] == NAME
        variation = ShareTypeVariation.objects.get(pk=created.data["id"])
        assert variation.size_name == NAME

        updated = api_client.patch(
            reverse("share_type_variation-detail", args=[variation.pk]),
            {"size_name": "Kleine Kiste"},
            format="json",
        )

        assert updated.status_code == status.HTTP_200_OK, updated.data
        variation.refresh_from_db()
        assert (variation.size, variation.size_name) == ("M", "Kleine Kiste")

    def test_a_size_created_without_a_name_has_none(self, api_client, tenant):
        created = self._create(api_client, _vegetables())

        assert created.status_code == status.HTTP_201_CREATED, created.data
        assert created.data["size_name"] == ""

    def test_the_share_types_list_names_its_sizes_in_use(self, api_client, tenant):
        share_type = ShareTypeFactory(share_option="CHICKEN_SHARE")
        ShareTypeVariationFactory(share_type=share_type, size="S", sort_order=1)
        ShareTypeVariationFactory(
            share_type=share_type, size="M", size_name="Klein, fein", sort_order=2
        )
        ShareTypeVariationFactory(
            share_type=share_type,
            size="L",
            sort_order=3,
            valid_from=datetime.date(2026, 4, 13),
        )

        rows = api_client.get(reverse("share_type-list")).data
        [row] = [row for row in rows if row["id"] == share_type.pk]

        assert row["active_sizes"] == [
            {"size": "S", "size_name": ""},
            {"size": "M", "size_name": "Klein, fein"},
        ]
        assert row["share_type_variation_sizes_in_use"] == "S, Klein, fein"

    def test_a_share_type_without_a_running_size_lists_none(self, api_client, tenant):
        share_type = ShareTypeFactory(share_option="CHICKEN_SHARE")

        rows = api_client.get(reverse("share_type-list")).data
        [row] = [row for row in rows if row["id"] == share_type.pk]

        assert row["active_sizes"] == []
        assert row["share_type_variation_sizes_in_use"] == ""


@pytest.mark.django_db
class TestComposedLabels:
    def test_a_subscription_names_its_size(self, tenant):
        unnamed, named = _unnamed_and_named_subscriptions()

        unnamed_data = SubscriptionSerializer(unnamed).data
        named_data = SubscriptionSerializer(named).data

        assert unnamed_data["share_type_variation_string"] == "Gemüse S"
        assert unnamed_data["share_type_variation_size_name"] == ""
        assert named_data["share_type_variation_string"] == f"Gemüse {NAME}"
        assert named_data["share_type_variation_size"] == "M"
        assert named_data["share_type_variation_size_name"] == NAME

    def test_a_member_delivery_names_the_delivered_and_the_ordered_size(self, tenant):
        share_type = _vegetables()
        station_day = DeliveryStationDayFactory()
        unnamed = _delivery(
            ShareTypeVariationFactory(share_type=share_type, size="S"), station_day
        )
        named = _delivery(
            ShareTypeVariationFactory(share_type=share_type, size="M", size_name=NAME),
            station_day,
        )

        unnamed_data = ShareDeliverySerializer(unnamed).data
        named_data = ShareDeliverySerializer(named).data

        assert unnamed_data["share_type_variation_size_name"] == ""
        assert unnamed_data["ordered_variation_size_name"] == ""
        assert named_data["share_type_variation_size"] == "M"
        assert named_data["share_type_variation_size_name"] == NAME
        assert named_data["ordered_variation_name"] == "M"
        assert named_data["ordered_variation_size_name"] == NAME

    def test_the_delivery_overview_names_each_size(self, api_client, tenant):
        share_type = _vegetables()
        station_day = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=2)
        )
        unnamed = _delivery(
            ShareTypeVariationFactory(share_type=share_type, size="S"), station_day
        )
        named = _delivery(
            ShareTypeVariationFactory(share_type=share_type, size="M", size_name=NAME),
            station_day,
        )

        resp = api_client.get(
            reverse("share_delivery_overview-list"),
            {"year": 2026, "delivery_station": station_day.delivery_station_id},
        )

        assert resp.status_code == status.HTTP_200_OK, resp.data
        rows = resp.json()
        if isinstance(rows, dict):
            rows = rows["results"]
        labels = {row["id"]: row["share_type_variation_string"] for row in rows}
        assert labels == {unnamed.id: "Gemüse S", named.id: f"Gemüse {NAME}"}

    def test_the_tour_overview_names_each_size(self, tenant):
        share_type = _vegetables()
        unnamed = ShareTypeVariationFactory(share_type=share_type, size="S")
        named = ShareTypeVariationFactory(
            share_type=share_type, size="M", size_name=NAME
        )

        metadata = DeliveryStationsToursOverviewView()._build_variations_metadata(
            ShareTypeVariation.objects.filter(pk__in=[unnamed.pk, named.pk])
            .select_related("share_type")
            .order_by("size")
        )

        assert [
            (entry["size"], entry["size_name"], entry["display_name"])
            for entry in metadata
        ] == [("M", NAME, f"Gemüse {NAME}"), ("S", "", "Gemüse S")]

    def test_the_variation_totals_carry_each_sizes_name(self, tenant, monkeypatch):
        share_type = _vegetables()
        unnamed = ShareTypeVariationFactory(share_type=share_type, size="S")
        named = ShareTypeVariationFactory(
            share_type=share_type, size="M", size_name=NAME
        )
        monkeypatch.setattr(
            share_type_variation_amounts,
            "_aggregated_rows",
            lambda **_: [
                {"variation_id": unnamed.pk, "count": 1},
                {"variation_id": named.pk, "count": 2},
            ],
        )

        rows = share_type_variation_amounts.get_total_quantity_of_share_type_variations(
            share_type=share_type, year=2026, delivery_week=15
        )

        assert [
            (
                row["share__share_type_variation__size"],
                row["share__share_type_variation__size_name"],
            )
            for row in rows
        ] == [("S", ""), ("M", NAME)]

    def test_the_variation_totals_go_by_sort_order_before_size(
        self, tenant, monkeypatch
    ):
        share_type = _vegetables()
        variations = [
            ShareTypeVariationFactory(
                share_type=share_type, size=size, sort_order=sort_order
            )
            for size, sort_order in (("L", 2), ("S", 1), ("M", 0))
        ]
        monkeypatch.setattr(
            share_type_variation_amounts,
            "_aggregated_rows",
            lambda **_: [
                {"variation_id": variation.pk, "count": 1} for variation in variations
            ],
        )

        rows = share_type_variation_amounts.get_total_quantity_of_share_type_variations(
            share_type=share_type, year=2026, delivery_week=15
        )

        assert [row["share__share_type_variation__size"] for row in rows] == [
            "M",
            "S",
            "L",
        ]
