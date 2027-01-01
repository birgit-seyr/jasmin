"""What a harvest or purchase booked as expected leaves in the stock.

The planned movement keeps the full plan, and the booked amount takes its place.
The lists ask for the plan less the stock, and booking that amount uses the
leftover up, so next week's list doesn't take it off once more.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.commissioning.models import Harvest, Purchase
from apps.commissioning.services.documentation_summary_service import (
    DocumentationSummaryService,
)
from apps.commissioning.services.stock_service import StockService
from apps.commissioning.tests.factories import ShareArticleFactory, StorageFactory
from apps.commissioning.tests.tests_services.test_preparation_lists import (
    TUESDAY,
    WEDNESDAY,
    WEEK,
    YEAR,
    _left_over_on_sunday,
    _listed,
    _plan_share_line,
)

NEXT_WEEK = WEEK + 1


def _plan_both_weeks(article, *, harvested_on):
    """50 KG for the shares of this week and of the next, packed on Wednesday."""
    for week in (WEEK, NEXT_WEEK):
        _plan_share_line(
            article,
            "50",
            harvested_on=harvested_on,
            packed_on=WEDNESDAY,
            delivered=(week, WEDNESDAY),
        )


def _book_as_expected(model, article, storage, amount):
    """What the button of the documentation page sends for the row."""
    item = {
        "id": article.id,
        "year": YEAR,
        "delivery_week": WEEK,
        "storage": storage.id,
        f"theoretical_{model}_amount": Decimal(amount),
        f"theoretical_{model}_unit": "KG",
        f"theoretical_{model}_size": "M",
    }
    if model == "harvest":
        item["day_number"] = TUESDAY
        DocumentationSummaryService.bulk_set_as_expected({"selectedData": [item]})
    else:
        DocumentationSummaryService.bulk_set_purchase_as_expected(
            {"selectedData": [item]}
        )


def _stock_after_packing(article, storage):
    row = StockService.get_theoretical_current_stock(YEAR, WEEK, WEDNESDAY)[
        (article.id, "KG", "M", storage.id)
    ]
    return row["theoretical_current_stock"]


@pytest.mark.django_db
@pytest.mark.usefixtures("tenant", "clock_before_the_planned_weeks")
@pytest.mark.parametrize(
    ("model", "model_class"), [("harvest", Harvest), ("purchase", Purchase)]
)
class TestStockAfterBookingAsExpected:
    @pytest.mark.parametrize(
        ("left_over", "booked", "left_after"),
        [
            pytest.param("20", "30", 0, id="the plan less the stock"),
            pytest.param("70", "0", 20, id="nothing, the stock covers the plan"),
            # A page loaded before the stock was taken off sends the whole plan.
            pytest.param("20", "50", 20, id="the whole plan"),
        ],
    )
    def test_next_weeks_list_takes_off_what_is_really_left(
        self, model, model_class, left_over, booked, left_after
    ):
        storage = StorageFactory(is_short_term_harvest_storage=True)
        article = ShareArticleFactory(is_purchased=model == "purchase")
        _left_over_on_sunday(article, storage, left_over)
        _plan_both_weeks(article, harvested_on=TUESDAY if model == "harvest" else None)
        listed = _listed(model, TUESDAY)
        assert listed[f"theoretical_{model}_amount"] == Decimal("50")
        assert listed["theoretical_current_stock"] == Decimal(left_over)

        _book_as_expected(model, article, storage, booked)

        entry = model_class.objects.get(share_article=article, delivery_week=WEEK)
        assert entry.amount == Decimal(booked)
        assert _stock_after_packing(article, storage) == left_after
        next_week = _listed(model, TUESDAY, week=NEXT_WEEK)
        assert next_week[f"theoretical_{model}_amount"] == Decimal("50")
        assert next_week["theoretical_current_stock"] == Decimal(left_after)

    def test_a_covered_plan_nobody_books_stays_in_the_stock(self, model, model_class):
        """Nothing is booked on the row, so the planned 50 KG count as brought
        in beside the 70 KG already there."""
        storage = StorageFactory(is_short_term_harvest_storage=True)
        article = ShareArticleFactory(is_purchased=model == "purchase")
        _left_over_on_sunday(article, storage, "70")

        _plan_both_weeks(article, harvested_on=TUESDAY if model == "harvest" else None)

        entry = model_class.objects.get(share_article=article, delivery_week=WEEK)
        assert entry.amount is None
        assert _stock_after_packing(article, storage) == 70
