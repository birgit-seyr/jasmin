"""A share planning row's stock before each delivery day's shares are packed.

It is read at the close of the day before the packing day: the packing day the
week's shares carry, else the delivery day's default, else the delivery day,
a week back when it falls after the delivery day; a share without one is
packed on its delivery day, and shares packed on different days are read
before the first. Over the storages it sums what the packing draws on: a
storage's count, else its calculated stock, nothing below 0. Every row gets it for
every delivery day running in its week whose day before packing is today or
past, from the planning list and from a saved row alike; before that day it
would rest on plans alone. Once an article's harvest of the packing day itself
is entered, that day's harvest movements are added to its storages. What else
is packed on the packing day comes off.

The planning's stock at the start of a week that isn't past takes in the
harvests, purchases and waste entered for the week, and an article harvested
without a plan gets a row of its own. Each row also carries what the week's
other packing takes from its article: orders and the other share options. The
week's own harvests and packing dated in the week before, as a harvesting or
packing day after the delivery day is, are counted in the week rather than in
the stock it starts with.

The stock itself comes from the stock service, which answers per day here and
is asked for the rows' articles only.
The clock is frozen on Saturday 14 November 2026, the end of ISO week 46,
unless a test moves it earlier in the week.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
import time_machine
from django.utils import timezone

from apps.commissioning.models import Share, SharesDeliveryDay
from apps.commissioning.services.available_stock import (
    add_available_stock,
    available_stock_key,
)
from apps.commissioning.services.share_content_service import ShareContentService
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    ForecastFactory,
    HarvestFactory,
    MovementShareArticleFactory,
    OrderContentFactory,
    OrderFactory,
    PurchaseFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    StorageFactory,
    TheoreticalHarvestFactory,
    TheoreticalPurchaseFactory,
    WashAmountFactory,
    WasteFactory,
)

WEEK = 46
TUESDAY, WEDNESDAY, THURSDAY, FRIDAY, SATURDAY = 1, 2, 3, 4, 5
STOCK = (
    "apps.commissioning.services.available_stock.StockService"
    ".get_theoretical_current_stock"
)


@pytest.fixture(autouse=True)
def _saturday_of_week_46():
    with time_machine.travel(datetime.datetime(2026, 11, 14, 12, 0), tick=False):
        yield


def _on(day_of_november):
    """The clock moved to that day of November 2026, at noon."""
    return time_machine.travel(
        datetime.datetime(2026, 11, day_of_november, 12, 0), tick=False
    )


def _stock_on(stock_by_day):
    """The stock service answering ``stock_by_day[(year, week, day_index)]``,
    and nothing for any other day."""
    return patch(
        STOCK,
        side_effect=lambda year, delivery_week, day_number, **_scope: stock_by_day.get(
            (year, delivery_week, day_number), {}
        ),
    )


def _in_stock(article, amount, storage="st-cellar", unit="KG", size="M", **values):
    return {
        (article.id, unit, size, storage): {
            "theoretical_current_stock": Decimal(amount),
            "current_stock_amount": None,
            **values,
        }
    }


def _row(article, unit="KG", size="M"):
    return {
        "year": 2026,
        "delivery_week": WEEK,
        "share_article": article.id,
        "unit": unit,
        "size": size,
    }


def _available(day, article, stock_by_day):
    row = _row(article)
    with _stock_on(stock_by_day):
        add_available_stock([row], "HARVEST_SHARE")
    return row[available_stock_key(day.id)]


@pytest.mark.django_db
class TestTheDayTheStockIsReadOn:
    def test_a_day_packed_on_its_delivery_day_reads_the_day_before(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)

        available = _available(
            friday, article, {(2026, WEEK, THURSDAY): _in_stock(article, "12")}
        )

        assert available == 12.0

    def test_a_day_packed_the_day_before_reads_the_day_before_packing(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(
            day_number=FRIDAY, default_packing_day=THURSDAY
        )

        available = _available(
            friday,
            article,
            {
                (2026, WEEK, WEDNESDAY): _in_stock(article, "9"),
                (2026, WEEK, THURSDAY): _in_stock(article, "1"),
            },
        )

        assert available == 9.0

    def test_a_packing_day_after_the_delivery_day_lies_in_the_week_before(self, tenant):
        article = ShareArticleFactory()
        tuesday = SharesDeliveryDayFactory(
            day_number=TUESDAY, default_packing_day=SATURDAY
        )

        available = _available(
            tuesday, article, {(2026, WEEK - 1, FRIDAY): _in_stock(article, "4")}
        )

        assert available == 4.0

    def test_the_weeks_shares_carry_the_packing_day_of_their_own(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        share = ShareFactory(
            year=2026,
            delivery_week=WEEK,
            delivery_day=friday,
            share_type_variation=ShareTypeVariationFactory(),
        )
        share.packing_day = WEDNESDAY
        share.save()

        available = _available(
            friday,
            article,
            {
                (2026, WEEK, TUESDAY): _in_stock(article, "7"),
                (2026, WEEK, THURSDAY): _in_stock(article, "1"),
            },
        )

        assert available == 7.0

    def test_a_share_without_a_packing_day_is_packed_on_its_delivery_day(self, tenant):
        # As the packing movements date it, whatever the day's default says.
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(
            day_number=FRIDAY, default_packing_day=WEDNESDAY
        )
        share = ShareFactory(
            year=2026,
            delivery_week=WEEK,
            delivery_day=friday,
            share_type_variation=ShareTypeVariationFactory(),
        )
        Share.objects.filter(pk=share.pk).update(packing_day=None)

        available = _available(
            friday,
            article,
            {
                (2026, WEEK, TUESDAY): _in_stock(article, "9"),
                (2026, WEEK, THURSDAY): _in_stock(article, "5"),
            },
        )

        assert available == 5.0

    def test_shares_packed_on_different_days_read_before_the_first(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        for packing_day in (THURSDAY, WEDNESDAY):
            share = ShareFactory(
                year=2026,
                delivery_week=WEEK,
                delivery_day=friday,
                share_type_variation=ShareTypeVariationFactory(),
            )
            share.packing_day = packing_day
            share.save()

        available = _available(
            friday,
            article,
            {
                (2026, WEEK, TUESDAY): _in_stock(article, "4"),
                (2026, WEEK, WEDNESDAY): _in_stock(article, "8"),
            },
        )

        assert available == 4.0

    def test_a_day_without_a_default_packing_day_packs_on_its_delivery_day(
        self, tenant
    ):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=None)

        available = _available(
            friday,
            article,
            {
                (2026, WEEK, WEDNESDAY): _in_stock(article, "9"),
                (2026, WEEK, THURSDAY): _in_stock(article, "5"),
            },
        )

        assert available == 5.0


@pytest.mark.django_db
class TestWhenTheStockIsShown:
    def test_not_before_the_day_before_packing(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        row = _row(article)

        # Wednesday: Friday's shares are read on Thursday, still to come.
        with _on(11), _stock_on({}) as stock_service:
            add_available_stock([row], "HARVEST_SHARE")

        assert available_stock_key(friday.id) not in row
        stock_service.assert_not_called()

    def test_from_the_day_before_packing_itself(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)

        with _on(12):
            available = _available(
                friday, article, {(2026, WEEK, THURSDAY): _in_stock(article, "6")}
            )

        assert available == 6.0

    def test_each_day_of_the_week_from_its_own_day_before_packing(self, tenant):
        article = ShareArticleFactory()
        wednesday = SharesDeliveryDayFactory(
            day_number=WEDNESDAY, default_packing_day=WEDNESDAY
        )
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        row = _row(article)

        with _on(11), _stock_on({(2026, WEEK, TUESDAY): _in_stock(article, "20")}):
            add_available_stock([row], "HARVEST_SHARE")

        assert row[available_stock_key(wednesday.id)] == 20.0
        assert available_stock_key(friday.id) not in row


@pytest.mark.django_db
class TestTheStockOfARow:
    def test_sums_the_calculated_stock_of_the_storages(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        stock = {
            **_in_stock(article, "10", storage="st-cellar"),
            **_in_stock(article, "5", storage="st-cold"),
            # Another unit of the same article isn't the row's.
            **_in_stock(article, "50", unit="PCS"),
        }

        available = _available(friday, article, {(2026, WEEK, THURSDAY): stock})

        assert available == 15.0

    def test_takes_each_storage_as_the_packing_draws_on_it(self, tenant):
        # A count stands for its storage's calculated stock; a storage below
        # zero holds nothing to draw on.
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        stock = {
            **_in_stock(article, "10", storage="st-cellar"),
            **_in_stock(
                article, "5", storage="st-cold", current_stock_amount=Decimal("3")
            ),
            **_in_stock(article, "-4", storage="st-field"),
        }

        available = _available(friday, article, {(2026, WEEK, THURSDAY): stock})

        assert available == 13.0

    def test_is_never_below_zero_and_zero_when_nothing_is_in_stock(self, tenant):
        short, missing = ShareArticleFactory(), ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        stock = {(2026, WEEK, THURSDAY): _in_stock(short, "-4")}

        assert _available(friday, short, stock) == 0.0
        assert _available(friday, missing, stock) == 0.0

    def test_every_delivery_day_of_the_week_gets_its_own_reading(self, tenant):
        article = ShareArticleFactory()
        wednesday = SharesDeliveryDayFactory(
            day_number=WEDNESDAY, default_packing_day=WEDNESDAY
        )
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        # Starts after this week, so not one of its days.
        SharesDeliveryDayFactory(
            day_number=SATURDAY, valid_from=datetime.date(2026, 12, 7)
        )
        row = _row(article)

        with _stock_on(
            {
                (2026, WEEK, TUESDAY): _in_stock(article, "20"),
                (2026, WEEK, THURSDAY): _in_stock(article, "6"),
            }
        ):
            add_available_stock([row], "HARVEST_SHARE")

        available = {key: value for key, value in row.items() if "available" in key}
        assert available == {
            available_stock_key(wednesday.id): 20.0,
            available_stock_key(friday.id): 6.0,
        }

    def test_days_packed_on_the_same_day_read_it_once(self, tenant):
        article = ShareArticleFactory()
        SharesDeliveryDayFactory(day_number=THURSDAY, default_packing_day=WEDNESDAY)
        SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=WEDNESDAY)

        with _stock_on({}) as stock_service:
            add_available_stock([_row(article)], "HARVEST_SHARE")

        stock_service.assert_called_once_with(
            year=2026,
            delivery_week=WEEK,
            day_number=TUESDAY,
            entity_filter={"share_article_id": [article.id]},
        )

    def test_the_stock_is_read_for_the_rows_articles_only(self, tenant):
        carrots, beets = ShareArticleFactory(), ShareArticleFactory()
        SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)

        with _stock_on({}) as stock_service:
            add_available_stock(
                [_row(carrots), _row(beets), _row(carrots)], "HARVEST_SHARE"
            )

        assert stock_service.call_args.kwargs["entity_filter"] == {
            "share_article_id": sorted([carrots.id, beets.id])
        }


def _harvest_movement(article, day_of_november, amount, storage, entered):
    """A harvest movement at noon of that day of November 2026: an entered
    harvest's correction, or a planned harvest."""
    documentation = {
        "year": 2026,
        "delivery_week": WEEK,
        "day_number": datetime.date(2026, 11, day_of_november).weekday(),
        "share_article": article,
        "storage": storage,
    }
    source = (
        {"harvest": HarvestFactory(**documentation)}
        if entered
        else {"theoretical_harvest": TheoreticalHarvestFactory(**documentation)}
    )
    return MovementShareArticleFactory(
        date=timezone.make_aware(datetime.datetime(2026, 11, day_of_november, 12, 0)),
        movement_type="HARVEST",
        share_article=article,
        amount=Decimal(amount),
        storage=storage,
        is_theoretical=not entered,
        **source,
    )


@pytest.mark.django_db
class TestTheHarvestOfThePackingDay:
    def test_an_entered_harvest_of_the_packing_day_counts(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        field = StorageFactory(is_short_term_harvest_storage=True)
        # Planned 5 kg on Friday the 13th, entered as 8: the correction is 3.
        _harvest_movement(article, 13, "5", field, entered=False)
        _harvest_movement(article, 13, "3", field, entered=True)
        thursday = {
            **_in_stock(article, "2", storage=field.id),
            **_in_stock(article, "1", storage="st-cellar"),
        }

        available = _available(friday, article, {(2026, WEEK, THURSDAY): thursday})

        assert available == 11.0

    def test_it_adds_to_a_count_of_the_day_before(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(article, 13, "4", field, entered=True)
        thursday = _in_stock(
            article, "9", storage=field.id, current_stock_amount=Decimal("3")
        )

        available = _available(friday, article, {(2026, WEEK, THURSDAY): thursday})

        assert available == 7.0

    def test_a_planned_harvest_of_the_packing_day_waits_for_its_entry(self, tenant):
        carrots, beets = ShareArticleFactory(), ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(carrots, 13, "6", field, entered=True)
        _harvest_movement(beets, 13, "5", field, entered=False)
        row = _row(beets)

        with _stock_on({(2026, WEEK, THURSDAY): _in_stock(beets, "2")}):
            add_available_stock([_row(carrots), row], "HARVEST_SHARE")

        assert row[available_stock_key(friday.id)] == 2.0

    def test_a_plan_in_a_storage_the_harvest_was_not_entered_in_stays_out(self, tenant):
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        field = StorageFactory(is_short_term_harvest_storage=True)
        cellar = StorageFactory()
        _harvest_movement(article, 13, "5", field, entered=False)
        _harvest_movement(article, 13, "3", cellar, entered=True)

        available = _available(
            friday,
            article,
            {(2026, WEEK, THURSDAY): _in_stock(article, "2", storage=field.id)},
        )

        assert available == 5.0

    def test_a_harvest_of_another_day_is_left_to_the_reading(self, tenant):
        # Thursday's harvest is in Thursday's stock already.
        article = ShareArticleFactory()
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(article, 12, "6", field, entered=True)

        available = _available(
            friday, article, {(2026, WEEK, THURSDAY): _in_stock(article, "2")}
        )

        assert available == 2.0


@pytest.mark.django_db
class TestThePlanningRows:
    def _line(self):
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        station_day = DeliveryStationDayFactory(delivery_day=friday)
        line = ShareContentFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=WEEK,
                delivery_day=friday,
                share_type_variation=ShareTypeVariationFactory(),
            ),
            share_article=ShareArticleFactory(),
            delivery_station=station_day.delivery_station,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )
        return friday, line

    def test_the_planning_list_carries_it(self, tenant):
        friday, line = self._line()

        with _stock_on({(2026, WEEK, THURSDAY): _in_stock(line.share_article, "30")}):
            rows = ShareContentService().get_share_content_for_week(
                year=2026,
                delivery_week=WEEK,
                share_option=line.share.share_type_variation.share_type.share_option,
            )

        [row] = [row for row in rows if row["share_article"] == line.share_article_id]
        assert row[available_stock_key(friday.id)] == 30.0

    def test_a_saved_row_carries_it(self, tenant):
        friday, line = self._line()

        with _stock_on({(2026, WEEK, THURSDAY): _in_stock(line.share_article, "30")}):
            row = ShareContentService().get_group_data([line])

        assert row is not None
        assert row[available_stock_key(friday.id)] == 30.0


SUNDAY_BEFORE_THE_WEEK = (2026, WEEK - 1, 6)


def _documented(article, storage):
    return {
        "year": 2026,
        "delivery_week": WEEK,
        "share_article": article,
        "storage": storage,
    }


def _purchase_movement(article, day_of_november, amount, storage, planned_for=None):
    """A purchase movement at noon of that day of November 2026: an entered
    purchase's correction, or the purchase planned for the content line
    ``planned_for``."""
    source = (
        {"purchase": PurchaseFactory(**_documented(article, storage))}
        if planned_for is None
        else {
            "theoretical_purchase": TheoreticalPurchaseFactory(
                **_documented(article, storage), share_content=planned_for
            )
        }
    )
    return MovementShareArticleFactory(
        date=timezone.make_aware(datetime.datetime(2026, 11, day_of_november, 12, 0)),
        movement_type="PURCHASE",
        share_article=article,
        amount=Decimal(amount),
        storage=storage,
        is_theoretical=planned_for is not None,
        **source,
    )


def _waste_movement(article, day_of_november, amount, storage):
    """An entered waste's movement at noon of that day of November 2026."""
    return MovementShareArticleFactory(
        date=timezone.make_aware(datetime.datetime(2026, 11, day_of_november, 12, 0)),
        movement_type="WASTE",
        share_article=article,
        amount=Decimal(amount),
        storage=storage,
        waste=WasteFactory(**_documented(article, storage)),
    )


def _planning_row(article, week=WEEK):
    """The article's row of the week's harvest-share planning, or None."""
    rows = ShareContentService().get_share_content_for_week(
        year=2026, delivery_week=week, share_option="HARVEST_SHARE"
    )
    return next((row for row in rows if row["share_article"] == article.id), None)


@pytest.mark.django_db
class TestTheStockAtTheStartOfTheWeek:
    """The harvests, purchases and waste entered for the week are added to the
    stock it started with, whether the week runs or is still to come; a planned
    harvest or purchase waits for its entry, washing stays out, and a past week
    keeps the stock it started with."""

    def _planned(self, article):
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
        return ShareContentFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=WEEK,
                delivery_day=friday,
                share_type_variation=ShareTypeVariationFactory(),
            ),
            share_article=article,
            delivery_station=DeliveryStationDayFactory(
                delivery_day=friday
            ).delivery_station,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )

    def test_takes_in_the_harvests_entered_this_week(self, tenant):
        carrots = ShareArticleFactory()
        self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(carrots, 9, "8", field, entered=True)
        # Tuesday's harvest is planned only.
        _harvest_movement(carrots, 10, "7", field, entered=False)

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "2")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 10.0
        assert row["harvested_this_week"] == 8.0

    def test_a_saved_row_carries_it(self, tenant):
        carrots = ShareArticleFactory()
        line = self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(carrots, 9, "8", field, entered=True)

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "2")}):
            row = ShareContentService().get_group_data([line])

        assert row is not None
        assert row["current_stock_begin_of_week"] == 10.0
        assert row["harvested_this_week"] == 8.0

    def test_a_week_still_to_come_takes_in_its_entered_harvests(self, tenant):
        carrots = ShareArticleFactory()
        self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(carrots, 9, "8", field, entered=True)
        _harvest_movement(carrots, 10, "5", field, entered=True)

        # The Friday before the week.
        with _on(6), _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "2")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 15.0
        assert row["harvested_this_week"] == 13.0

    def test_a_plan_in_a_storage_the_harvest_was_not_entered_in_stays_out(self, tenant):
        carrots = ShareArticleFactory()
        self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        cellar = StorageFactory()
        _harvest_movement(carrots, 9, "10", field, entered=False)
        _harvest_movement(carrots, 9, "10", cellar, entered=True)

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "2")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 12.0
        assert row["harvested_this_week"] == 10.0

    def test_a_harvest_filling_up_a_storage_below_zero_adds_nothing(self, tenant):
        carrots = ShareArticleFactory()
        self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(carrots, 9, "30", field, entered=True)
        sunday = {
            **_in_stock(carrots, "-50", storage=field.id),
            **_in_stock(carrots, "15", storage="st-cellar"),
        }

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: sunday}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 15.0
        assert row["harvested_this_week"] == 0.0

    def test_a_harvest_counts_beside_a_count_in_another_storage(self, tenant):
        carrots = ShareArticleFactory()
        self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(carrots, 9, "6", field, entered=True)
        counted_cellar = _in_stock(
            carrots, "9", storage="st-cellar", current_stock_amount=Decimal("4")
        )

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: counted_cellar}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 10.0
        assert row["current_stock_note"] == "gezählt"
        assert row["current_stock_source"] == "counted"
        assert row["current_stock_inventory_note"] == ""

    def test_an_unplanned_harvest_gets_a_row_of_its_own(self, tenant):
        beans = ShareArticleFactory()
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(beans, 9, "6", field, entered=True)

        with _stock_on({}):
            row = _planning_row(beans)

        assert row is not None
        assert row["is_stock_only"] is True
        assert row["current_stock_begin_of_week"] == 6.0
        assert row["harvested_this_week"] == 6.0

    def test_an_unplanned_row_stands_in_the_alphabet_among_the_planned(self, tenant):
        basil = ShareArticleFactory(name="Basilikum im Bund")
        mushrooms = ShareArticleFactory(name="Champignons braun")
        cucumbers = ShareArticleFactory(name="Gurken lang")
        line = self._planned(basil)
        ShareContentFactory(
            share=line.share,
            share_article=cucumbers,
            delivery_station=line.delivery_station,
            amount=Decimal("3"),
            unit="KG",
            size="M",
        )
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(mushrooms, 9, "6", field, entered=True)

        with _stock_on({}):
            rows = ShareContentService().get_share_content_for_week(
                year=2026, delivery_week=WEEK, share_option="HARVEST_SHARE"
            )

        ours = {basil.id, mushrooms.id, cucumbers.id}
        assert [
            (row["share_article_name"], row.get("is_stock_only", False))
            for row in rows
            if row["share_article"] in ours
        ] == [
            ("Basilikum im Bund", False),
            ("Champignons braun", True),
            ("Gurken lang", False),
        ]

    def test_takes_in_the_purchases_entered_this_week(self, tenant):
        carrots = ShareArticleFactory()
        line = self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        long_term = StorageFactory(is_long_term_harvest_storage=True)
        # Planned 7 kg on Tuesday, entered as 10: the correction is 3.
        _purchase_movement(carrots, 10, "7", field, planned_for=line)
        _purchase_movement(carrots, 10, "3", field)
        # Planned only.
        _purchase_movement(carrots, 10, "5", long_term, planned_for=line)

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "2")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 12.0
        assert row["harvested_this_week"] == 0.0

    def test_the_waste_entered_this_week_comes_off(self, tenant):
        carrots = ShareArticleFactory()
        self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(carrots, 9, "8", field, entered=True)
        _waste_movement(carrots, 11, "-3", field)

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "2")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 7.0
        # The harvest still counts in full against its forecast.
        assert row["harvested_this_week"] == 8.0

    def test_washing_stays_out(self, tenant):
        carrots = ShareArticleFactory()
        self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        MovementShareArticleFactory(
            date=timezone.make_aware(datetime.datetime(2026, 11, 10, 12, 0)),
            movement_type="WASH",
            share_article=carrots,
            amount=Decimal("-4"),
            storage=field,
            wash_amount=WashAmountFactory(
                year=2026, delivery_week=WEEK, share_article=carrots, storage=field
            ),
        )

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "2")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 2.0

    def test_a_past_week_keeps_the_stock_it_started_with(self, tenant):
        carrots = ShareArticleFactory()
        self._planned(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_movement(carrots, 9, "6", field, entered=True)

        with _on(17), _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "2")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 2.0
        assert row["harvested_this_week"] == 0.0


def _packing(
    article, day_of_november, amount, *, share_content=None, order_week=WEEK, **movement
):
    """A packing movement at noon of that day of November 2026: of
    ``share_content``'s shares, else of a reseller order of ``order_week``,
    with the ``movement`` fields given."""
    source = (
        {"movement_type": "SHARECONTENT", "share_content": share_content}
        if share_content
        else {
            "movement_type": "ORDERCONTENT",
            "order_content": OrderContentFactory(
                order=OrderFactory(
                    year=2026, delivery_week=order_week, day_number=FRIDAY
                ),
                share_article=article,
            ),
        }
    )
    return MovementShareArticleFactory(
        date=timezone.make_aware(datetime.datetime(2026, 11, day_of_november, 12, 0)),
        share_article=article,
        amount=-Decimal(amount),
        is_theoretical=True,
        **movement,
        **source,
    )


def _friday_line(article, share_option="HARVEST_SHARE"):
    """A content line of ``article`` in week 46's shares of ``share_option``,
    delivered on Friday."""
    friday = SharesDeliveryDay.objects.filter(day_number=FRIDAY).first()
    if friday is None:
        friday = SharesDeliveryDayFactory(day_number=FRIDAY, default_packing_day=FRIDAY)
    return ShareContentFactory(
        share=ShareFactory(
            year=2026,
            delivery_week=WEEK,
            delivery_day=friday,
            share_type_variation=ShareTypeVariationFactory(
                share_type=ShareTypeFactory(share_option=share_option)
            ),
        ),
        share_article=article,
        delivery_station=DeliveryStationDayFactory(
            delivery_day=friday
        ).delivery_station,
        amount=Decimal("5"),
        unit="KG",
        size="M",
    )


@pytest.mark.django_db
class TestWhatElseIsPackedOnThePackingDay:
    """Orders, the other delivery days and the other share options packed on the
    same date leave less for the day's own shares, which stay out of the
    figure."""

    def _available(self, article, day):
        row = _row(article)
        with _stock_on({(2026, WEEK, THURSDAY): _in_stock(article, "30")}):
            add_available_stock([row], "HARVEST_SHARE")
        return row[available_stock_key(day.id)]

    def test_orders_and_other_share_options_come_off(self, tenant):
        carrots = ShareArticleFactory()
        own = _friday_line(carrots)
        fruit = _friday_line(carrots, share_option="HARVEST_SHARE_FRUIT")
        _packing(carrots, 13, "20", share_content=own)
        _packing(carrots, 13, "4", share_content=fruit)
        _packing(carrots, 13, "7.5")

        assert self._available(carrots, own.share.delivery_day) == 18.5

    def test_two_delivery_days_packed_together_leave_each_other_less(self, tenant):
        carrots = ShareArticleFactory()
        friday_line = _friday_line(carrots)
        saturday = SharesDeliveryDayFactory(
            day_number=SATURDAY, default_packing_day=FRIDAY
        )
        share = ShareFactory(
            year=2026,
            delivery_week=WEEK,
            delivery_day=saturday,
            share_type_variation=friday_line.share.share_type_variation,
        )
        Share.objects.filter(pk=share.pk).update(packing_day=FRIDAY)
        saturday_line = ShareContentFactory(
            share=share, share_article=carrots, unit="KG", size="M"
        )
        _packing(carrots, 13, "20", share_content=friday_line)
        _packing(carrots, 13, "18", share_content=saturday_line)

        assert self._available(carrots, friday_line.share.delivery_day) == 12.0
        assert self._available(carrots, saturday) == 10.0

    def test_packing_of_another_date_is_left_to_the_reading(self, tenant):
        carrots = ShareArticleFactory()
        own = _friday_line(carrots)
        _packing(carrots, 12, "5")
        _packing(carrots, 14, "6")

        assert self._available(carrots, own.share.delivery_day) == 30.0

    def test_it_never_goes_below_zero(self, tenant):
        carrots = ShareArticleFactory()
        own = _friday_line(carrots)
        _packing(carrots, 13, "50")

        assert self._available(carrots, own.share.delivery_day) == 0.0


THE_SATURDAY_BEFORE = 7


def _harvest_the_saturday_before(
    article, amount, storage, *, planned_for=None, day_of_november=THE_SATURDAY_BEFORE
):
    """A harvest movement on Saturday 7 November, or another day of the week
    before week 46: the harvest planned for the forecast of week
    ``planned_for``, or, without one, an entered harvest's correction."""
    documentation = {
        "year": 2026,
        "delivery_week": WEEK - 1,
        "day_number": datetime.date(2026, 11, day_of_november).weekday(),
        "share_article": article,
        "storage": storage,
    }
    source = (
        {"harvest": HarvestFactory(**documentation)}
        if planned_for is None
        else {
            "theoretical_harvest": TheoreticalHarvestFactory(
                **documentation,
                share_content=None,
                forecast=ForecastFactory(
                    year=2026,
                    delivery_week=planned_for,
                    share_article=article,
                    storage=storage,
                ),
            )
        }
    )
    return MovementShareArticleFactory(
        date=timezone.make_aware(datetime.datetime(2026, 11, day_of_november, 12, 0)),
        movement_type="HARVEST",
        share_article=article,
        amount=Decimal(amount),
        storage=storage,
        is_theoretical=planned_for is not None,
        **source,
    )


def _count_the_saturday_before(article, storage, counted_amount):
    """An inventory row late on Saturday 7 November, after the day's work."""
    return MovementShareArticleFactory(
        date=timezone.make_aware(
            datetime.datetime(2026, 11, THE_SATURDAY_BEFORE, 23, 0)
        ),
        movement_type="INVENTORY",
        share_article=article,
        amount=Decimal("0"),
        counted_amount=counted_amount,
        storage=storage,
    )


@pytest.mark.django_db
class TestTheWeeksOwnDaysInTheWeekBefore:
    """A harvesting or packing day after the delivery day lies in the week
    before, so the stock at the close of the Sunday before holds it. The week's
    own harvests there are left to its forecast, an entered one counting
    against it, and its own packing to the plan or the other demand; another
    week's stay in the stock."""

    def test_a_harvest_planned_for_the_week_is_left_to_the_forecast(self, tenant):
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "32", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 2.0
        assert row["harvested_this_week"] == 0.0

    def test_its_entered_harvest_stays_and_counts_against_the_forecast(self, tenant):
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        # Planned 30 kg, entered as 35: the correction is 5.
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)
        _harvest_the_saturday_before(carrots, "5", field)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "37", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 37.0
        assert row["harvested_this_week"] == 35.0

    def test_a_harvest_planned_for_another_week_stays_in_the_stock(self, tenant):
        # 10 kg planned for the week before on the Friday, 30 for this week on
        # the Saturday.
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(
            carrots, "10", field, planned_for=WEEK - 1, day_of_november=6
        )
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "42", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 12.0
        assert row["harvested_this_week"] == 0.0

    def test_a_saved_row_leaves_the_harvest_to_the_forecast(self, tenant):
        carrots = ShareArticleFactory()
        line = _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "32", storage=field.id)}
        ):
            row = ShareContentService().get_group_data([line])

        assert row is not None
        assert row["current_stock_begin_of_week"] == 2.0

    def test_an_entered_harvest_shared_with_another_week_counts_its_rest(self, tenant):
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        # Planned 30 kg for this week and 10 for the week before, entered as 45.
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)
        _harvest_the_saturday_before(carrots, "10", field, planned_for=WEEK - 1)
        _harvest_the_saturday_before(carrots, "5", field)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "47", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 47.0
        assert row["harvested_this_week"] == 35.0

    def test_a_past_week_counts_its_harvest_of_the_saturday_before(self, tenant):
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)
        _harvest_the_saturday_before(carrots, "5", field)

        with (
            _on(17),
            _stock_on(
                {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "37", storage=field.id)}
            ),
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 37.0
        assert row["harvested_this_week"] == 35.0

    def test_its_own_shares_packed_then_are_left_to_the_plan(self, tenant):
        carrots = ShareArticleFactory()
        own = _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _packing(carrots, THE_SATURDAY_BEFORE, "30", share_content=own, storage=field)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "10", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 40.0
        assert row["other_demand_this_week"] == 0.0

    def test_its_orders_and_other_share_options_packed_then_are_other_demand(
        self, tenant
    ):
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        fruit = _friday_line(carrots, share_option="HARVEST_SHARE_FRUIT")
        field = StorageFactory(is_short_term_harvest_storage=True)
        _packing(carrots, THE_SATURDAY_BEFORE, "7.5", storage=field)
        _packing(carrots, THE_SATURDAY_BEFORE, "3", share_content=fruit, storage=field)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "29.5", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 40.0
        assert row["other_demand_this_week"] == 10.5

    def test_another_weeks_packing_then_stays_in_the_stock(self, tenant):
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _packing(
            carrots, THE_SATURDAY_BEFORE, "7.5", order_week=WEEK - 1, storage=field
        )

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "32.5", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 32.5
        assert row["other_demand_this_week"] == 0.0

    def test_a_harvest_washed_on_into_another_storage_still_leaves(self, tenant):
        # Harvested into the long-term storage, washed into the short-term one
        # the same Saturday, and the week's shares packed from it then: each
        # storage ends at 0.
        carrots = ShareArticleFactory()
        own = _friday_line(carrots)
        long_term = StorageFactory(is_long_term_harvest_storage=True)
        short_term = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(carrots, "30", long_term, planned_for=WEEK)
        _packing(
            carrots, THE_SATURDAY_BEFORE, "30", share_content=own, storage=short_term
        )
        sunday = {
            **_in_stock(carrots, "0", storage=long_term.id),
            **_in_stock(carrots, "0", storage=short_term.id),
        }

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: sunday}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 0.0
        assert row["harvested_this_week"] == 0.0

    def test_a_harvest_entered_into_another_storage_counts_against_the_forecast(
        self, tenant
    ):
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        cellar = StorageFactory()
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)
        _harvest_the_saturday_before(carrots, "30", cellar)
        sunday = {
            **_in_stock(carrots, "30", storage=field.id),
            **_in_stock(carrots, "30", storage=cellar.id),
        }

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: sunday}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 30.0
        assert row["harvested_this_week"] == 30.0

    def test_a_row_without_the_forecast_keeps_the_harvest(self, tenant):
        # The fruit shares' harvest and packing of the Saturday before; the
        # harvest-share page has no line of the article, so its row shows the
        # stock without a forecast.
        carrots = ShareArticleFactory(share_option="HARVEST_SHARE")
        fruit = _friday_line(carrots, share_option="HARVEST_SHARE_FRUIT")
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)
        _packing(carrots, THE_SATURDAY_BEFORE, "30", share_content=fruit, storage=field)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "5", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["is_stock_only"] is True
        still_free = row["current_stock_begin_of_week"] - row["other_demand_this_week"]
        assert still_free == 5.0

    def test_a_storage_counted_after_the_plan_keeps_its_count(self, tenant):
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)
        _count_the_saturday_before(carrots, field, counted_amount=Decimal("60"))

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "60", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 60.0

    def test_an_inventory_row_without_a_count_leaves_the_plan_out(self, tenant):
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)
        _count_the_saturday_before(carrots, field, counted_amount=None)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "32", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 2.0

    def test_its_packing_goes_back_into_a_storage_counted_since(self, tenant):
        # 80 kg, the week's shares take 50, and the 30 left are counted.
        carrots = ShareArticleFactory()
        own = _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _packing(carrots, THE_SATURDAY_BEFORE, "50", share_content=own, storage=field)
        _count_the_saturday_before(carrots, field, counted_amount=Decimal("30"))

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "30", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 80.0

    def test_its_packing_short_of_stock_still_shows_the_shortage(self, tenant):
        # 10 kg in the cellar for the week's 30 kg of shares: the packing takes
        # the 10 and leaves the field storage 20 below zero.
        carrots = ShareArticleFactory()
        own = _friday_line(carrots)
        cellar = StorageFactory()
        field = StorageFactory(is_short_term_harvest_storage=True)
        _packing(carrots, THE_SATURDAY_BEFORE, "10", share_content=own, storage=cellar)
        _packing(carrots, THE_SATURDAY_BEFORE, "20", share_content=own, storage=field)
        sunday = {
            **_in_stock(carrots, "0", storage=cellar.id),
            **_in_stock(carrots, "-20", storage=field.id),
        }

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: sunday}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 10.0

    def test_leaving_the_plan_out_doesnt_take_the_stock_below_zero(self, tenant):
        # The field storage was 20 below zero before the 30 kg planned for
        # the week, which count as nothing.
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "10", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 0.0

    def test_an_entry_on_a_day_without_the_weeks_plan_is_the_week_befores(self, tenant):
        # 20 kg harvested unplanned on the Wednesday before and packed for an
        # order of that week; 30 kg planned for this week on the Saturday.
        carrots = ShareArticleFactory()
        _friday_line(carrots)
        field = StorageFactory(is_short_term_harvest_storage=True)
        _harvest_the_saturday_before(carrots, "20", field, day_of_november=4)
        _packing(carrots, 4, "20", order_week=WEEK - 1, storage=field)
        _harvest_the_saturday_before(carrots, "30", field, planned_for=WEEK)

        with _stock_on(
            {SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "32", storage=field.id)}
        ):
            row = _planning_row(carrots)

        assert row is not None
        assert row["current_stock_begin_of_week"] == 2.0
        assert row["harvested_this_week"] == 0.0


@pytest.mark.django_db
class TestTheWeeksOtherDemand:
    """What the week's other packing takes from the row's article: reseller
    orders and the other share options' shares, packed Monday to Sunday. The
    row's own shares stay out, which the page subtracts itself, and so does
    another week's packing before the Monday, which the stock at its start
    holds already."""

    def _line(self, article, share_option="HARVEST_SHARE"):
        friday = SharesDeliveryDay.objects.filter(day_number=FRIDAY).first()
        if friday is None:
            friday = SharesDeliveryDayFactory(
                day_number=FRIDAY, default_packing_day=FRIDAY
            )
        return ShareContentFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=WEEK,
                delivery_day=friday,
                share_type_variation=ShareTypeVariationFactory(
                    share_type=ShareTypeFactory(share_option=share_option)
                ),
            ),
            share_article=article,
            delivery_station=DeliveryStationDayFactory(
                delivery_day=friday
            ).delivery_station,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )

    def test_counts_the_orders_and_other_share_options_packed_this_week(self, tenant):
        carrots = ShareArticleFactory()
        own = self._line(carrots)
        fruit = self._line(carrots, share_option="HARVEST_SHARE_FRUIT")
        _packing(carrots, 12, "7.5")
        _packing(carrots, 13, "3", share_content=fruit)
        _packing(carrots, 13, "30", share_content=own)

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "40")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["other_demand_this_week"] == 10.5

    def test_another_weeks_packing_before_the_monday_stays_out(self, tenant):
        carrots = ShareArticleFactory()
        self._line(carrots)
        _packing(carrots, 7, "7.5", order_week=WEEK - 1)

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "40")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["other_demand_this_week"] == 0.0

    def test_a_stock_only_row_carries_it(self, tenant):
        carrots = ShareArticleFactory(share_option="HARVEST_SHARE")
        _packing(carrots, 12, "4")

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "40")}):
            row = _planning_row(carrots)

        assert row is not None
        assert row["is_stock_only"] is True
        assert row["other_demand_this_week"] == 4.0

    def test_a_saved_row_carries_it(self, tenant):
        carrots = ShareArticleFactory()
        own = self._line(carrots)
        _packing(carrots, 12, "7.5")
        _packing(carrots, 13, "30", share_content=own)

        with _stock_on({SUNDAY_BEFORE_THE_WEEK: _in_stock(carrots, "40")}):
            row = ShareContentService().get_group_data([own])

        assert row is not None
        assert row["other_demand_this_week"] == 7.5
