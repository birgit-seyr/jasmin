"""A manual correction with a minus takes its amount off the planned stock."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
import time_machine

from apps.commissioning.models import MovementShareArticle
from apps.commissioning.services import DocumentationSummaryService
from apps.commissioning.tests.factories import ShareArticleFactory, StorageFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _freeze_clock():
    # The Monday of ISO week 41, a week before the corrected one.
    with time_machine.travel(datetime.datetime(2026, 10, 5, 12, 0), tick=False):
        yield


@pytest.fixture()
def storages(tenant):
    return {
        "short": StorageFactory(is_short_term_harvest_storage=True),
        "long": StorageFactory(is_long_term_harvest_storage=True),
    }


def _correct(model, amount, article=None):
    """Enter ``amount`` as the correction and return its movements by storage."""
    article = article or ShareArticleFactory(is_purchased=True)
    amount_key = "amount_share_content" if model == "harvest" else "amount"
    DocumentationSummaryService.add_additional_theoretical_amount(
        {
            "year": 2026,
            "delivery_week": 42,
            "day_number": 1,
            "share_article": article.pk,
            "unit": "KG",
            "size": "M",
            amount_key: amount,
        },
        model,
    )
    movements = MovementShareArticle.objects.filter(
        share_article=article, is_theoretical=True
    )
    return {movement.storage_id: movement.amount for movement in movements}


class TestNegativeCorrection:
    @pytest.mark.parametrize("model", ["harvest", "purchase"])
    def test_takes_the_amount_off_the_short_term_storage(self, storages, model):
        assert _correct(model, "-20") == {storages["short"].pk: Decimal("-20")}

    @pytest.mark.parametrize("model", ["washamount", "cleanamount"])
    def test_leaves_the_amount_in_the_long_term_storage(self, storages, model):
        assert _correct(model, "-20") == {
            storages["long"].pk: Decimal("20"),
            storages["short"].pk: Decimal("-20"),
        }

    def test_zero_moves_nothing_and_clears_an_earlier_minus(self, storages):
        article = ShareArticleFactory()
        _correct("harvest", "-20", article)

        assert _correct("harvest", "0", article) == {}
