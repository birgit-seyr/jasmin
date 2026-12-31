"""The planning page's rows read the sizes of their forecasts in one query,
however many rows have a forecast."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.commissioning.services.share_content_service import ShareContentService
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    ForecastFactory,
    ForecastShareTypeVariationFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
)


@pytest.mark.django_db
@patch(
    "apps.commissioning.services.share_content_frontend.StockService.get_theoretical_current_stock",
    return_value={},
)
def test_the_forecasts_sizes_are_read_in_one_query(_mock_stock, tenant):
    variation = ShareTypeVariationFactory()
    delivery_day = SharesDeliveryDayFactory(day_number=2)
    station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
    share = ShareFactory(
        year=2026,
        delivery_week=15,
        delivery_day=delivery_day,
        share_type_variation=variation,
    )
    article = ShareArticleFactory()
    contents = []
    for unit in ("KG", "PCS"):
        ForecastShareTypeVariationFactory(
            forecast=ForecastFactory(share_article=article, unit=unit, size="M"),
            share_type_variation=variation,
        )
        contents.append(
            ShareContentFactory(
                share=share,
                share_article=article,
                delivery_station=station_day.delivery_station,
                amount=Decimal("1"),
                unit=unit,
                size="M",
            )
        )

    with CaptureQueriesContext(connection) as captured:
        rows = ShareContentService().get_share_content_as_frontend_data(contents)

    assert [row["forecast_share_type_variation_ids"] for row in rows] == [
        [variation.pk],
        [variation.pk],
    ]
    reads = [
        query["sql"]
        for query in captured.captured_queries
        if 'FROM "commissioning_forecastsharetypevariation"' in query["sql"]
    ]
    assert len(reads) == 1
