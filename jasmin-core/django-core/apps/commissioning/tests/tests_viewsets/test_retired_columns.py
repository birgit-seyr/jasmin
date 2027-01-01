"""Retired columns: gone from the database and the API, accepted and ignored on
write.

Nothing acts on them. A tab of a release that still had them sends them back with
a row it loaded, and its save must go through. ``test_members_viewsets.py`` holds
that for a member's bank details.
"""

from __future__ import annotations

import pytest
from django.db import connection
from django.urls import reverse
from rest_framework import status

from apps.commissioning.models import (
    Member,
    Order,
    OrdersDeliveryDay,
    Season,
    ShareArticle,
    SharesDeliveryDay,
)
from apps.commissioning.tests.factories import (
    OrderContentFactory,
    OrdersDeliveryDayFactory,
    ResellerFactory,
    SeasonFactory,
    ShareArticleFactory,
    SharesDeliveryDayFactory,
)

ARTICLE_ECHO = {
    "seller_2": "some-reseller",
    "default_offer_unit": "KG",
    "default_harvesting_unit": "KG",
    "default_packing_boxes_unit": "PCS",
    "default_market_unit": "BUNCH",
}


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("model", "retired"),
    [
        (Member, {"iban", "account_owner"}),
        (Season, {"weeks_without_delivery"}),
        (
            ShareArticle,
            {
                "seller_2_id",
                "default_offer_unit",
                "default_harvesting_unit",
                "default_packing_boxes_unit",
                "default_market_unit",
            },
        ),
        (SharesDeliveryDay, {"acronym"}),
        (OrdersDeliveryDay, {"acronym"}),
        (Order, {"last_possible_ordering_day"}),
    ],
)
def test_retired_columns_are_gone(tenant, model, retired):
    with connection.cursor() as cursor:
        columns = {
            column.name
            for column in connection.introspection.get_table_description(
                cursor, model._meta.db_table
            )
        }

    assert {field.column for field in model._meta.concrete_fields} <= columns
    assert columns.isdisjoint(retired)


@pytest.mark.django_db
@pytest.mark.usefixtures("tenant")
class TestRetiredColumnsOnWrite:
    @pytest.mark.parametrize(
        ("route", "row_factory", "change", "echo"),
        [
            (
                "season",
                SeasonFactory,
                {"valid_until": "2026-12-20"},
                {"weeks_without_delivery": [1, 52]},
            ),
            (
                "share_article",
                ShareArticleFactory,
                {"description": "Bunched"},
                ARTICLE_ECHO,
            ),
            (
                "share_delivery_day",
                SharesDeliveryDayFactory,
                {"name": "Midweek"},
                {"acronym": "WE"},
            ),
            (
                "orders_delivery_day",
                OrdersDeliveryDayFactory,
                {"default_packing_day": 3},
                {"acronym": "WE"},
            ),
            (
                "order_contents",
                OrderContentFactory,
                {"note": "Ring twice"},
                {"last_possible_ordering_day": 6},
            ),
        ],
    )
    def test_a_save_that_echoes_them_keeps_its_other_changes(
        self, api_client, route, row_factory, change, echo
    ):
        row = row_factory()
        url = reverse(f"{route}-detail", kwargs={"pk": row.pk})

        resp = api_client.patch(url, {**change, **echo}, format="json")

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert {field: resp.data[field] for field in change} == change
        assert set(echo).isdisjoint(resp.data)

    def test_a_new_order_line_that_sends_the_deadline_is_saved(self, api_client):
        reseller = ResellerFactory()
        body = {
            "share_article": ShareArticleFactory().pk,
            "reseller": reseller.pk,
            "year": 2026,
            "delivery_week": 15,
            "day_number": 3,
            "amount": "12",
            "price_per_unit": "2.5",
            "unit": "KG",
            "size": "M",
            "last_possible_ordering_day": None,
        }

        resp = api_client.post(reverse("order_contents-list"), body, format="json")

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert "last_possible_ordering_day" not in resp.data
        assert Order.objects.filter(reseller=reseller).exists()
