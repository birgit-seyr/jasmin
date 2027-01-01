"""An order line's harvest follows the forecasts of its article and size.

It is planned only while the week has such a forecast, whichever of the two was
entered first.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.commissioning.models import (
    MovementShareArticle,
    TheoreticalHarvest,
)
from apps.commissioning.models.choices import MovementTypeOptions
from apps.commissioning.services.forecast_service import ForecastService
from apps.commissioning.services.recompute import recompute_order_contents
from apps.commissioning.tests.factories import (
    OfferFactory,
    OrderContentFactory,
    OrderFactory,
    ShareArticleFactory,
    StorageFactory,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("clock_before_the_planned_weeks"),
]


@pytest.fixture
def article(tenant):
    StorageFactory(is_short_term_harvest_storage=True)
    return ShareArticleFactory()


def _order_line(**kwargs):
    line = OrderContentFactory(**{"amount": Decimal("20"), **kwargs})
    recompute_order_contents([line.pk])
    return line


def _enter_forecast(article, **kwargs):
    return ForecastService().create_forecast_with_related_objects(
        {
            "year": 2026,
            "delivery_week": 15,
            "share_article": article,
            "amount": Decimal("100"),
            "unit": "KG",
            "size": "M",
            **kwargs,
        }
    )


def _planned_harvest(line) -> list[Decimal]:
    return list(
        TheoreticalHarvest.objects.filter(order_content=line).values_list(
            "amount", flat=True
        )
    )


def _harvest_movements() -> int:
    return MovementShareArticle.objects.filter(
        movement_type=MovementTypeOptions.HARVEST, is_theoretical=True
    ).count()


class TestForecastEnteredAfterTheOrder:
    def test_it_plans_the_orders_harvest(self, article):
        line = _order_line(share_article=article)
        assert _planned_harvest(line) == []

        _enter_forecast(article)

        assert _planned_harvest(line) == [Decimal("20")]
        assert _harvest_movements() == 1

    def test_it_plans_an_offers_order_line(self, article):
        line = _order_line(
            offer=OfferFactory(share_article=article), share_article=None
        )

        _enter_forecast(article)

        assert _planned_harvest(line) == [Decimal("20")]

    @pytest.mark.parametrize(
        "elsewhere", [{"size": "L"}, {"delivery_week": 16}], ids=["size", "week"]
    )
    def test_another_size_or_week_plans_nothing(self, article, elsewhere):
        line = _order_line(share_article=article)

        _enter_forecast(article, **elsewhere)

        assert _planned_harvest(line) == []

    def test_every_order_of_the_week_is_planned(self, article):
        lines = [
            _order_line(share_article=article, order=OrderFactory(day_number=day))
            for day in (2, 4)
        ]

        _enter_forecast(article)

        assert [_planned_harvest(line) for line in lines] == [
            [Decimal("20")],
            [Decimal("20")],
        ]


class TestForecastDeleted:
    def _delete(self, api_client, forecast):
        response = api_client.delete(reverse("forecast-detail", args=[forecast.pk]))
        assert response.status_code == 204, response.content

    def test_entered_again_in_another_unit_it_plans_the_order_again(
        self, api_client, article
    ):
        line = _order_line(share_article=article)
        self._delete(api_client, _enter_forecast(article))
        assert _planned_harvest(line) == []
        assert _harvest_movements() == 0

        _enter_forecast(article, unit="PCS")

        assert _planned_harvest(line) == [Decimal("20")]

    def test_a_second_forecast_of_the_article_keeps_the_harvest_planned(
        self, api_client, article
    ):
        line = _order_line(share_article=article)
        first = _enter_forecast(article)
        second = _enter_forecast(article, unit="PCS")
        planned_by = TheoreticalHarvest.objects.get(order_content=line).forecast

        self._delete(api_client, planned_by)

        left = TheoreticalHarvest.objects.get(order_content=line)
        assert {planned_by.pk, left.forecast_id} == {first.pk, second.pk}
        assert left.amount == Decimal("20")
