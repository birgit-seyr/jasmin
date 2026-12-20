"""The Orders page's row for an offer no order has taken yet."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
import time_machine
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.commissioning.services.order_content_rows import serialize_unused_offer
from apps.commissioning.services.order_content_service import OrderContentService
from apps.commissioning.tests.factories import (
    OfferFactory,
    ResellerFactory,
    ShareArticleNetPriceFactory,
)
from apps.commissioning.utils.tax_rate_utils import article_pricing_on_date


@pytest.mark.django_db
class TestUnusedOfferRow:
    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_the_vat_rate_is_the_one_of_the_offers_week(self, tenant):
        rate_now = ShareArticleNetPriceFactory(tax_rate=Decimal("7.00"))
        ShareArticleNetPriceFactory(
            share_article=rate_now.share_article,
            tax_rate=Decimal("10.00"),
            valid_from=datetime.date(2027, 1, 4),
        )

        pricing = article_pricing_on_date(
            [rate_now.share_article_id], datetime.date(2027, 1, 11)
        )

        assert pricing[rate_now.share_article_id].tax_rate == Decimal("10.00")

    def test_prices_are_two_decimal_strings(self, tenant):
        offer = OfferFactory(
            price_1=Decimal("2.4"), price_2=Decimal("2.20"), price_3=None
        )

        row = serialize_unused_offer(offer, Decimal("7.00"))

        assert (row["price_1"], row["price_2"], row["price_3"]) == (
            "2.40",
            "2.20",
            None,
        )
        assert row["price_per_unit"] is None

    def test_the_list_reads_the_vat_rates_in_one_query(self, tenant):
        first = OfferFactory(is_finalized=True)
        reseller = ResellerFactory(offer_group=first.offer_group)
        offers = [
            first,
            *(
                OfferFactory(
                    is_finalized=True,
                    year=first.year,
                    delivery_week=first.delivery_week,
                    offer_group=first.offer_group,
                )
                for _ in range(3)
            ),
        ]
        for offer in offers:
            ShareArticleNetPriceFactory(share_article=offer.share_article)

        with CaptureQueriesContext(connection) as captured:
            result = OrderContentService.get_offers_and_order_content(
                reseller, first.year, first.delivery_week, 0
            )

        assert len(result["items"]) == len(offers)
        pricing_reads = [
            query
            for query in captured.captured_queries
            if 'FROM "commissioning_sharearticlenetprice"' in query["sql"]
        ]
        assert len(pricing_reads) == 1
