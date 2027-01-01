"""Integration tests for the preparation lists shown to gardeners:

    - Harvesting list   (model="harvest")
    - Washing list      (model="washamount")
    - Cleaning list     (model="cleanamount")

For each list we create *several* ``ShareContent`` rows pointing at the same
ShareArticle/day/unit/size combination (so they should aggregate into one
summary row), trigger the real ``ShareContentService`` pipeline to produce
``Theoretical*`` rows + movements, then read back through
``DocumentationSummaryService.get_summary`` and assert the totals are correct.

In addition we add one regression test for the variation-count endpoint used
by ``PlanningShareContentBase`` to make sure that joker deliveries are
**excluded** from the count (only "real" deliveries count).

The subscription-totals helper ``batch_get_physical_variation_totals_for_week``
is patched in the share-content tests so the focus stays on the aggregation
of multiple ShareContent rows rather than on subscription counting.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.commissioning.models import (
    CleanAmount,
    Forecast,
    Harvest,
    MovementShareArticle,
    SharesDeliveryDay,
    Storage,
    TheoreticalCleanAmount,
    TheoreticalHarvest,
    TheoreticalWashAmount,
    WashAmount,
)
from apps.commissioning.services.documentation_service import (
    GenericDocumentationService,
)
from apps.commissioning.services.documentation_summary_service import (
    DocumentationSummaryService,
)
from apps.commissioning.services.order_content_service import OrderContentService
from apps.commissioning.services.share_content_service import ShareContentService
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ForecastFactory,
    MemberFactory,
    OrderContentFactory,
    OrderFactory,
    PaymentCycleFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
    StorageFactory,
    SubscriptionFactory,
)
from apps.commissioning.utils.share_type_variation_amounts import (
    batch_get_physical_variation_totals_for_week,
    get_physical_share_type_variation_totals,
)

YEAR = 2026
WEEK = 15
# SharesDeliveryDayFactory defaults: default_harvesting_day = default_washing_day
# = default_cleaning_day = 1 (Tuesday).  We use day_number=2 (Wednesday) for the
# delivery itself so harvest/wash/clean stay at day=1 ≤ delivery_day=2 and
# therefore don't roll back into the previous ISO week.
DELIVERY_DAY = 2
ACTIVITY_DAY = 1  # = default_harvesting_day / washing_day / cleaning_day

TOTALS_PATCH_PATH = (
    "apps.commissioning.services.share_content_stock"
    ".batch_get_physical_variation_totals_for_weeks"
)


def _patch_totals(totals):
    """Patch the multi-week totals batch with a fake returning ``totals``
    (the single-week shape the tests build) for every requested week."""
    return patch(
        TOTALS_PATCH_PATH,
        side_effect=lambda physical_variations, year, weeks: {
            week: totals for week in weeks
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_totals(share_contents, *, quantity):
    """Build the dict structure returned by
    ``batch_get_physical_variation_totals_for_week`` so each ShareContent
    contributes ``quantity`` share_type_variations
    (= ``share_content.amount * quantity`` units of theoretical demand).
    """
    basic: dict[tuple, Decimal] = {}
    station: dict[tuple, Decimal] = {}
    for sc in share_contents:
        basic[(sc.share.delivery_day_id, sc.share.share_type_variation_id)] = Decimal(
            str(quantity)
        )
        station[
            (
                sc.share.delivery_day_id,
                sc.share.share_type_variation_id,
                sc.delivery_station_id,
            )
        ] = Decimal(str(quantity))
    return {"basic": basic, "tour": {}, "station": station}


def _make_totals_per_sc(per_sc_quantity):
    """Build totals dict where each ShareContent has its own quantity.

    ``per_sc_quantity`` maps a ShareContent → quantity (int/Decimal).
    """
    basic: dict[tuple, Decimal] = {}
    station: dict[tuple, Decimal] = {}
    for sc, qty in per_sc_quantity.items():
        q = Decimal(str(qty))
        basic[(sc.share.delivery_day_id, sc.share.share_type_variation_id)] = q
        station[
            (
                sc.share.delivery_day_id,
                sc.share.share_type_variation_id,
                sc.delivery_station_id,
            )
        ] = q
    return {"basic": basic, "tour": {}, "station": station}


@pytest.fixture
def shared_delivery_day(tenant):
    """A single SharesDeliveryDay reused across all ShareContents in a test.

    SharesDeliveryDay has ``overlap_unique_fields = ("day_number",)`` so we
    cannot create two rows with the same ``day_number`` and overlapping
    validity windows in one test.
    """
    return SharesDeliveryDayFactory(day_number=DELIVERY_DAY)


@pytest.fixture
def short_term_storage(tenant):
    return StorageFactory(is_short_term_harvest_storage=True)


def _build_share_contents(
    *,
    article,
    sdd,
    count,
    sc_amount=Decimal("5"),
    forecast=None,
    washing=False,
    cleaning=False,
    station=None,
):
    """Create ``count`` ShareContent rows for one (article, day, station)
    bucket. Each gets its own ShareTypeVariation so the patched totals dict
    can address them independently.
    """
    if station is None:
        station = DeliveryStationFactory()
        DeliveryStationDayFactory(delivery_station=station, delivery_day=sdd)
    # If the caller passed a pre-existing station they are responsible for
    # creating its DeliveryStationDay (only one is allowed per (station, day))

    contents = []
    for _ in range(count):
        stv = ShareTypeVariationFactory()
        share = ShareFactory(
            year=YEAR,
            delivery_week=WEEK,
            delivery_day=sdd,
            share_type_variation=stv,
        )
        sc_kwargs = dict(
            share=share,
            share_article=article,
            delivery_station=station,
            amount=sc_amount,
            unit="KG",
            size="M",
            washing=washing,
            cleaning=cleaning,
        )
        if forecast is not None:
            sc_kwargs["forecast"] = forecast
        contents.append(ShareContentFactory(**sc_kwargs))
    return contents


# ─────────────────────────────────────────────────────────────────────────────
# Harvesting list
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestHarvestingListAggregation:
    """Several ShareContents pointing at the same article must aggregate into
    a single harvesting-list summary row whose ``theoretical_harvest_amount``
    equals the sum of every contributing ``TheoreticalHarvest.amount``.

    The pipeline auto-creates a placeholder ``Harvest`` row, so the test does
    not need to create one manually.
    """

    @patch.object(
        DocumentationSummaryService,
        "_get_theoretical_stock_map",
        return_value={},
    )
    def test_aggregates_multiple_share_contents(
        self, _mock_stock, shared_delivery_day, short_term_storage
    ):
        article = ShareArticleFactory()
        forecast = ForecastFactory(
            share_article=article,
            year=YEAR,
            delivery_week=WEEK,
            size="M",
            storage=short_term_storage,
        )

        # 3 share contents × amount 5 × quantity 4 = 60 KG total demand
        contents = _build_share_contents(
            article=article,
            sdd=shared_delivery_day,
            count=3,
            forecast=forecast,
        )
        totals = _make_totals(contents, quantity=4)

        with _patch_totals(totals):
            ShareContentService().create_all_theoretical_objects(contents)

        # sanity – pipeline created one TheoreticalHarvest per ShareContent
        assert TheoreticalHarvest.objects.count() == 3
        per_sc_amount = Decimal("5") * Decimal("4")  # 20
        assert all(
            th.amount == per_sc_amount for th in TheoreticalHarvest.objects.all()
        )
        # placeholder Harvest row was created automatically
        assert Harvest.objects.count() == 1

        result = DocumentationSummaryService.get_summary(
            year=YEAR,
            delivery_week=WEEK,
            model="harvest",
            day_number=ACTIVITY_DAY,
        )

        assert len(result) == 1
        row = result[0]
        assert row["share_article"] == article.pk
        assert row["unit"] == "KG"
        assert row["size"] == "M"
        # theoretical aggregates across all 3 share contents
        assert row["theoretical_harvest_amount"] == per_sc_amount * 3  # 60

    @patch.object(
        DocumentationSummaryService,
        "_get_theoretical_stock_map",
        return_value={},
    )
    def test_separates_different_articles(
        self, _mock_stock, shared_delivery_day, short_term_storage
    ):
        art_a = ShareArticleFactory()
        art_b = ShareArticleFactory()
        fc_a = ForecastFactory(
            share_article=art_a,
            year=YEAR,
            delivery_week=WEEK,
            size="M",
            storage=short_term_storage,
        )
        fc_b = ForecastFactory(
            share_article=art_b,
            year=YEAR,
            delivery_week=WEEK,
            size="M",
            storage=short_term_storage,
        )

        contents_a = _build_share_contents(
            article=art_a,
            sdd=shared_delivery_day,
            count=2,
            forecast=fc_a,
        )
        contents_b = _build_share_contents(
            article=art_b,
            sdd=shared_delivery_day,
            count=1,
            forecast=fc_b,
        )
        totals = _make_totals(contents_a + contents_b, quantity=2)

        with _patch_totals(totals):
            ShareContentService().create_all_theoretical_objects(
                contents_a + contents_b
            )

        result = DocumentationSummaryService.get_summary(
            year=YEAR, delivery_week=WEEK, model="harvest", day_number=ACTIVITY_DAY
        )

        by_article = {row["share_article"]: row for row in result}
        # 2 share-contents × 5 × 2 = 20 for A
        assert by_article[art_a.pk]["theoretical_harvest_amount"] == Decimal("20")
        # 1 share-content × 5 × 2 = 10 for B
        assert by_article[art_b.pk]["theoretical_harvest_amount"] == Decimal("10")

    @patch.object(
        DocumentationSummaryService,
        "_get_theoretical_stock_map",
        return_value={},
    )
    def test_sums_across_many_stations_and_amounts(
        self, _mock_stock, shared_delivery_day, short_term_storage
    ):
        """Realistic scenario: one share article, many delivery stations,
        every station has several ShareContents with *different* amounts and
        *different* subscription quantities. The harvesting-list summary must
        return the exact total: ``Σ (sc.amount × subscription_quantity)``.
        """
        article = ShareArticleFactory()
        forecast = ForecastFactory(
            share_article=article,
            year=YEAR,
            delivery_week=WEEK,
            size="M",
            storage=short_term_storage,
        )

        # Per-station mix of (sc_amount, subscription_quantity) tuples.
        # Sums per station (sc_amount * qty):
        station_specs = [
            [(Decimal("3"), 4), (Decimal("2"), 5)],  # 12 + 10 = 22
            [
                (Decimal("5"), 2),
                (Decimal("4"), 3),
                (Decimal("1"), 7),
            ],  # 10 + 12 + 7 = 29
            [(Decimal("6"), 1)],  #  6
            [(Decimal("2"), 10), (Decimal("3"), 2)],  # 20 + 6 = 26
        ]

        per_sc_quantity = {}
        all_contents = []
        expected_total = Decimal("0")

        for specs in station_specs:
            station = DeliveryStationFactory()
            DeliveryStationDayFactory(
                delivery_station=station, delivery_day=shared_delivery_day
            )
            for sc_amount, qty in specs:
                stv = ShareTypeVariationFactory()
                share = ShareFactory(
                    year=YEAR,
                    delivery_week=WEEK,
                    delivery_day=shared_delivery_day,
                    share_type_variation=stv,
                )
                sc = ShareContentFactory(
                    share=share,
                    share_article=article,
                    delivery_station=station,
                    amount=sc_amount,
                    unit="KG",
                    size="M",
                    forecast=forecast,
                )
                per_sc_quantity[sc] = qty
                all_contents.append(sc)
                expected_total += sc_amount * Decimal(qty)

        # Sanity: 22 + 29 + 6 + 26 = 83
        assert expected_total == Decimal("83")

        totals = _make_totals_per_sc(per_sc_quantity)

        with _patch_totals(totals):
            ShareContentService().create_all_theoretical_objects(all_contents)

        # One TheoreticalHarvest per ShareContent; their amounts sum to the total
        ths = list(TheoreticalHarvest.objects.all())
        assert len(ths) == len(all_contents)
        assert sum((th.amount or 0) for th in ths) == expected_total

        result = DocumentationSummaryService.get_summary(
            year=YEAR, delivery_week=WEEK, model="harvest", day_number=ACTIVITY_DAY
        )

        # Grouping is by (article, unit, size, day, storage) — NOT by station —
        # so we expect exactly one summary row.
        article_rows = [r for r in result if r["share_article"] == article.pk]
        assert len(article_rows) == 1, (
            f"Expected harvest to aggregate across stations into 1 row, "
            f"got {len(article_rows)}"
        )
        assert article_rows[0]["theoretical_harvest_amount"] == expected_total


# ─────────────────────────────────────────────────────────────────────────────
# Washing list
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestWashingListAggregation:
    """Only ShareContents flagged ``washing=True`` produce
    ``TheoreticalWashAmount`` rows; the washing-list summary must aggregate
    them per (article, unit, size, day).
    """

    @patch.object(
        DocumentationSummaryService,
        "_get_theoretical_stock_map",
        return_value={},
    )
    def test_aggregates_only_washing_share_contents(
        self, _mock_stock, shared_delivery_day, short_term_storage
    ):
        article = ShareArticleFactory()
        station = DeliveryStationFactory()
        DeliveryStationDayFactory(
            delivery_station=station, delivery_day=shared_delivery_day
        )

        washing_contents = _build_share_contents(
            article=article,
            sdd=shared_delivery_day,
            station=station,
            count=2,
            washing=True,
        )
        non_washing = _build_share_contents(
            article=article,
            sdd=shared_delivery_day,
            station=station,
            count=1,
            washing=False,
        )
        all_contents = washing_contents + non_washing
        totals = _make_totals(all_contents, quantity=3)

        with _patch_totals(totals):
            ShareContentService().create_all_theoretical_objects(all_contents)

        # only the washing-flagged contents produced TheoreticalWashAmount rows
        assert TheoreticalWashAmount.objects.count() == 2
        # placeholder WashAmount row was created automatically
        assert WashAmount.objects.count() == 1

        result = DocumentationSummaryService.get_summary(
            year=YEAR, delivery_week=WEEK, model="washamount", day_number=ACTIVITY_DAY
        )

        washing_rows = [r for r in result if r["share_article"] == article.pk]
        assert washing_rows, "expected at least one washing summary row"
        # 2 washing contents × 5 × 3 = 30
        assert (
            sum(r["theoretical_washamount_amount"] for r in washing_rows)
            == Decimal("5") * Decimal("3") * 2
        )


# ─────────────────────────────────────────────────────────────────────────────
# Cleaning list
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestCleaningListAggregation:
    """Mirror of the washing test for ``cleaning=True``."""

    @patch.object(
        DocumentationSummaryService,
        "_get_theoretical_stock_map",
        return_value={},
    )
    def test_aggregates_only_cleaning_share_contents(
        self, _mock_stock, shared_delivery_day, short_term_storage
    ):
        article = ShareArticleFactory()
        station = DeliveryStationFactory()
        DeliveryStationDayFactory(
            delivery_station=station, delivery_day=shared_delivery_day
        )

        cleaning_contents = _build_share_contents(
            article=article,
            sdd=shared_delivery_day,
            station=station,
            count=3,
            cleaning=True,
        )
        non_cleaning = _build_share_contents(
            article=article,
            sdd=shared_delivery_day,
            station=station,
            count=2,
            cleaning=False,
        )
        all_contents = cleaning_contents + non_cleaning
        totals = _make_totals(all_contents, quantity=2)

        with _patch_totals(totals):
            ShareContentService().create_all_theoretical_objects(all_contents)

        assert TheoreticalCleanAmount.objects.count() == 3
        assert CleanAmount.objects.count() == 1

        result = DocumentationSummaryService.get_summary(
            year=YEAR, delivery_week=WEEK, model="cleanamount", day_number=ACTIVITY_DAY
        )

        cleaning_rows = [r for r in result if r["share_article"] == article.pk]
        assert cleaning_rows, "expected at least one cleaning summary row"
        # 3 cleaning contents × 5 × 2 = 30
        assert (
            sum(r["theoretical_cleanamount_amount"] for r in cleaning_rows)
            == Decimal("5") * Decimal("2") * 3
        )


# ─────────────────────────────────────────────────────────────────────────────
# Washing and cleaning take from the long-term store
# ─────────────────────────────────────────────────────────────────────────────

MONDAY, TUESDAY = 0, 1


@pytest.fixture
def long_term_storage(tenant):
    return StorageFactory(is_long_term_harvest_storage=True)


def _plan_processed_line(sdd, article, *, washing=False, cleaning=False):
    """A share content of 5 KG for 2 shares, not marked as coming from the
    long-term store, harvested on Monday and washed or cleaned on Tuesday for
    the Wednesday delivery."""
    station = DeliveryStationFactory()
    DeliveryStationDayFactory(delivery_station=station, delivery_day=sdd)
    share = ShareFactory(
        year=YEAR,
        delivery_week=WEEK,
        delivery_day=sdd,
        share_type_variation=ShareTypeVariationFactory(),
        harvesting_day=MONDAY,
        washing_day=TUESDAY,
        cleaning_day=TUESDAY,
    )
    content = ShareContentFactory(
        share=share,
        share_article=article,
        delivery_station=station,
        amount=Decimal("5"),
        unit="KG",
        size="M",
        forecast=ForecastFactory(
            share_article=article, year=YEAR, delivery_week=WEEK, size="M"
        ),
        washing=washing,
        cleaning=cleaning,
        comes_from_long_term_storage=False,
    )
    with _patch_totals(_make_totals([content], quantity=2)):
        ShareContentService().create_all_theoretical_objects([content])


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_before_the_planned_weeks")
class TestWashingAndCleaningTakeFromTheLongTermStore:
    """Washing and cleaning take the goods out of the long-term store and put
    them into the short-term one, whether or not the line is marked as coming
    from the long-term store. What lies in the short-term store is then washed
    or cleaned already, and the lists subtract it."""

    def test_a_washed_line_is_harvested_into_the_long_term_store(
        self, shared_delivery_day, short_term_storage, long_term_storage
    ):
        _plan_processed_line(shared_delivery_day, ShareArticleFactory(), washing=True)

        assert TheoreticalHarvest.objects.get().storage == long_term_storage
        moves = {
            move.storage_id: move.amount
            for move in MovementShareArticle.objects.filter(movement_type="WASH")
        }
        assert moves == {
            long_term_storage.pk: Decimal("-10"),
            short_term_storage.pk: Decimal("10"),
        }

    def test_a_washed_line_stays_off_the_harvest_list(
        self, shared_delivery_day, short_term_storage, long_term_storage
    ):
        """A washed article is a storage good: it lies in the long-term store
        until it is washed, and no weekly harvest list names it."""
        _plan_processed_line(shared_delivery_day, ShareArticleFactory(), washing=True)

        rows = DocumentationSummaryService.get_summary(
            year=YEAR,
            delivery_week=WEEK,
            model="harvest",
            day_number=MONDAY,
            is_preparation_lists=True,
        )

        assert rows == []

    def test_without_a_long_term_store_a_washed_line_stays_short_term(
        self, shared_delivery_day, short_term_storage
    ):
        Storage.objects.filter(is_long_term_harvest_storage=True).update(
            is_long_term_harvest_storage=False
        )

        _plan_processed_line(shared_delivery_day, ShareArticleFactory(), washing=True)

        assert TheoreticalHarvest.objects.get().storage == short_term_storage
        assert not MovementShareArticle.objects.filter(movement_type="WASH").exists()

    def test_the_washing_list_subtracts_none_of_the_harvest_of_the_day_before(
        self, shared_delivery_day, short_term_storage, long_term_storage
    ):
        """Harvested on Monday, it waits in the long-term store until it is
        washed on Tuesday, so all of it is still to wash."""
        _plan_processed_line(shared_delivery_day, ShareArticleFactory(), washing=True)

        (row,) = DocumentationSummaryService.get_summary(
            year=YEAR, delivery_week=WEEK, model="washamount", day_number=TUESDAY
        )

        assert row["theoretical_washamount_amount"] == Decimal("10")
        assert row["theoretical_current_stock"] == Decimal("0")

    def test_the_cleaning_list_subtracts_what_is_cleaned_already(
        self, shared_delivery_day, short_term_storage, long_term_storage
    ):
        """4 KG counted in the short-term store on Monday evening are cleaned
        already and come off Tuesday's cleaning."""
        article = ShareArticleFactory()
        _plan_processed_line(shared_delivery_day, article, cleaning=True)
        MovementShareArticle.objects.create(
            movement_type="INVENTORY",
            share_article=article,
            unit="KG",
            size="M",
            storage=short_term_storage,
            date=timezone.make_aware(datetime.datetime(2026, 4, 6, 23, 0)),
            amount=Decimal("4"),
            counted_amount=Decimal("4"),
        )

        (row,) = DocumentationSummaryService.get_summary(
            year=YEAR, delivery_week=WEEK, model="cleanamount", day_number=TUESDAY
        )

        assert row["theoretical_cleanamount_amount"] == Decimal("10")
        assert row["theoretical_current_stock"] == Decimal("4")


# ─────────────────────────────────────────────────────────────────────────────
# The lists leave alone what is still to be packed
# ─────────────────────────────────────────────────────────────────────────────

WEDNESDAY, THURSDAY, FRIDAY = 2, 3, 4


def _forecast(article, week):
    """The article's forecast of the week, which all its lines share."""
    slot = {"share_article": article, "year": YEAR, "delivery_week": week, "size": "M"}
    forecast = Forecast.objects.filter(**slot).first()
    return forecast or ForecastFactory(**slot)


def _delivery_day(day_number):
    """The one delivery day of that weekday."""
    day = SharesDeliveryDay.objects.filter(day_number=day_number).first()
    return day or SharesDeliveryDayFactory(day_number=day_number)


def _plan_share_line(
    article, amount, *, packed_on, harvested_on=None, delivered=None, **line_fields
):
    """A share line of ``amount`` KG with its plans and its packing: harvested
    on ``harvested_on``, or without a forecast when that is None, washed or
    cleaned on Tuesday where ``line_fields`` say so, and delivered in the (week,
    day) ``delivered``, else on its packing day in week 15."""
    week, delivery_day_number = delivered or (WEEK, packed_on)
    content = ShareContentFactory(
        share=ShareFactory(
            year=YEAR,
            delivery_week=week,
            delivery_day=_delivery_day(delivery_day_number),
            share_type_variation=ShareTypeVariationFactory(),
            harvesting_day=harvested_on,
            packing_day=packed_on,
            washing_day=TUESDAY,
            cleaning_day=TUESDAY,
        ),
        share_article=article,
        amount=Decimal(amount),
        unit="KG",
        size="M",
        forecast=None if harvested_on is None else _forecast(article, week),
        **line_fields,
    )
    with _patch_totals(_make_totals([content], quantity=1)):
        ShareContentService().create_all_theoretical_objects([content])
        ShareContentService().create_movements([content])


def _plan_order_line(article, amount, *, harvested_on, packed_on, **line_fields):
    """An order line of ``amount`` KG with its plans and its packing, washed or
    cleaned on Wednesday where ``line_fields`` say so, delivered on its packing
    day."""
    _forecast(article, WEEK)
    line = OrderContentFactory(
        order=OrderFactory(
            year=YEAR,
            delivery_week=WEEK,
            day_number=packed_on,
            harvesting_day=harvested_on,
            packing_day=packed_on,
            washing_day=WEDNESDAY,
            cleaning_day=WEDNESDAY,
        ),
        share_article=article,
        amount=Decimal(amount),
        unit="KG",
        size="M",
        **line_fields,
    )
    OrderContentService.create_all_theoretical_objects([line])
    OrderContentService.create_movements([line])


def _plan_two_processing_days(article, processing):
    """60 KG for shares washed or cleaned on Tuesday and packed on Thursday,
    and 20 KG for an order on Wednesday and Friday, all harvested on Monday."""
    line = {processing: True}
    _plan_share_line(article, "60", harvested_on=MONDAY, packed_on=THURSDAY, **line)
    _plan_order_line(article, "20", harvested_on=MONDAY, packed_on=FRIDAY, **line)


def _left_over_on_sunday(article, storage, amount):
    """``amount`` KG counted in ``storage`` on the evening before week 15."""
    MovementShareArticle.objects.create(
        movement_type="INVENTORY",
        share_article=article,
        unit="KG",
        size="M",
        storage=storage,
        date=timezone.make_aware(datetime.datetime(2026, 4, 5, 23, 0)),
        amount=Decimal(amount),
        counted_amount=Decimal(amount),
    )


def _listed(model, day_number, week=WEEK):
    """The one row of the day's list."""
    (row,) = DocumentationSummaryService.get_summary(
        year=YEAR, delivery_week=week, model=model, day_number=day_number
    )
    return row


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_before_the_planned_weeks")
class TestTheListsLeaveAloneWhatIsStillToBePacked:
    """The stock a harvest, washing or cleaning list takes off is what no other
    share or order is still packed from. The harvest row's total goes into the
    crates and the phone's suggestion, its share and order part into the
    columns of the page and the printed list."""

    def test_an_order_harvested_between_the_shares_harvest_and_packing(
        self, short_term_storage
    ):
        """The 60 KG harvested on Monday are packed on Tuesday, so the order
        harvested on Tuesday finds nothing in stock."""
        article = ShareArticleFactory()
        _plan_share_line(article, "60", harvested_on=MONDAY, packed_on=TUESDAY)
        _plan_order_line(article, "20", harvested_on=TUESDAY, packed_on=WEDNESDAY)

        row = _listed("harvest", TUESDAY)

        assert row["theoretical_harvest_amount"] == Decimal("20")
        assert row["theoretical_current_stock"] == Decimal("0")
        assert row["theoretical_current_stock_share_content"] == Decimal("0")
        assert row["theoretical_current_stock_order_content"] == Decimal("0")

    def test_a_count_marked_for_resellers_frees_nothing_for_the_order(
        self, short_term_storage
    ):
        article = ShareArticleFactory()
        _plan_share_line(article, "60", harvested_on=MONDAY, packed_on=TUESDAY)
        _plan_order_line(article, "20", harvested_on=TUESDAY, packed_on=WEDNESDAY)
        # Monday evening's count finds what the harvest brought in.
        MovementShareArticle.objects.create(
            movement_type="INVENTORY",
            share_article=article,
            unit="KG",
            size="M",
            storage=short_term_storage,
            date=timezone.make_aware(datetime.datetime(2026, 4, 6, 23, 0)),
            amount=Decimal("0"),
            counted_amount=Decimal("60"),
            for_shares=True,
            for_resellers=True,
        )

        row = _listed("harvest", TUESDAY)

        assert row["theoretical_current_stock"] == Decimal("0")
        assert row["theoretical_current_stock_order_content"] == Decimal("0")

    def test_one_harvest_packed_on_two_days(self, short_term_storage):
        """Of Monday's harvest 40 KG are left on Tuesday evening, all of them
        for Thursday's packing."""
        article = ShareArticleFactory()
        _plan_share_line(article, "60", harvested_on=MONDAY, packed_on=TUESDAY)
        _plan_share_line(article, "40", harvested_on=MONDAY, packed_on=THURSDAY)
        _plan_order_line(article, "20", harvested_on=WEDNESDAY, packed_on=FRIDAY)

        row = _listed("harvest", WEDNESDAY)

        assert row["theoretical_harvest_amount"] == Decimal("20")
        assert row["theoretical_current_stock"] == Decimal("0")

    def test_two_share_deliveries_with_a_harvest_each(self, short_term_storage):
        article = ShareArticleFactory()
        _plan_share_line(article, "60", harvested_on=MONDAY, packed_on=WEDNESDAY)
        _plan_share_line(article, "50", harvested_on=TUESDAY, packed_on=THURSDAY)

        row = _listed("harvest", TUESDAY)

        assert row["theoretical_harvest_amount_share_content"] == Decimal("50")
        assert row["theoretical_current_stock_share_content"] == Decimal("0")

    def test_what_is_left_over_from_last_week_is_taken_off(self, short_term_storage):
        """The shares and the order of the day's own list bring their goods
        themselves: taking off all later packing would leave nothing of the
        10 KG."""
        article = ShareArticleFactory()
        _left_over_on_sunday(article, short_term_storage, "10")
        _plan_share_line(article, "60", harvested_on=MONDAY, packed_on=TUESDAY)
        _plan_order_line(article, "20", harvested_on=MONDAY, packed_on=WEDNESDAY)

        row = _listed("harvest", MONDAY)

        assert row["theoretical_harvest_amount"] == Decimal("80")
        assert row["theoretical_current_stock"] == Decimal("10")

    def test_what_is_left_over_beside_goods_still_to_pack(self, short_term_storage):
        """Of the 70 KG in stock on Monday evening 60 are packed on Tuesday."""
        article = ShareArticleFactory()
        _left_over_on_sunday(article, short_term_storage, "10")
        _plan_share_line(article, "60", harvested_on=MONDAY, packed_on=TUESDAY)
        _plan_order_line(article, "20", harvested_on=TUESDAY, packed_on=WEDNESDAY)

        row = _listed("harvest", TUESDAY)

        assert row["theoretical_current_stock"] == Decimal("10")

    def test_what_was_harvested_beyond_the_plan_is_free(self, short_term_storage):
        article = ShareArticleFactory()
        _plan_share_line(article, "60", harvested_on=MONDAY, packed_on=TUESDAY)
        _plan_order_line(article, "20", harvested_on=TUESDAY, packed_on=WEDNESDAY)
        harvest = Harvest.objects.get(share_article=article, day_number=MONDAY)
        harvest.amount = Decimal("70")
        harvest.save()
        GenericDocumentationService._upsert_movement(harvest)

        row = _listed("harvest", TUESDAY)

        assert row["theoretical_current_stock"] == Decimal("10")

    @pytest.mark.parametrize(
        ("for_shares", "left_for_shares", "left_for_orders"),
        [(None, "0", "25"), ("10", "10", "15"), ("40", "25", "0")],
    )
    def test_an_uncounted_leftover_covers_the_shares_then_the_orders(
        self, short_term_storage, for_shares, left_for_shares, left_for_orders
    ):
        """Sunday's count marks the stock of Monday's list only; on Tuesday the
        25 KG left over are uncounted."""
        article = ShareArticleFactory()
        _left_over_on_sunday(article, short_term_storage, "25")
        if for_shares:
            _plan_share_line(
                article, for_shares, harvested_on=TUESDAY, packed_on=WEDNESDAY
            )
        _plan_order_line(article, "20", harvested_on=TUESDAY, packed_on=THURSDAY)

        row = _listed("harvest", TUESDAY)

        assert row["theoretical_current_stock"] == Decimal("25")
        assert row["theoretical_current_stock_share_content"] == Decimal(
            left_for_shares
        )
        assert row["theoretical_current_stock_order_content"] == Decimal(
            left_for_orders
        )

    def test_a_count_for_the_shares_alone_stays_with_them(self, short_term_storage):
        article = ShareArticleFactory()
        _left_over_on_sunday(article, short_term_storage, "25")
        _plan_order_line(article, "20", harvested_on=MONDAY, packed_on=WEDNESDAY)

        row = _listed("harvest", MONDAY)

        assert row["theoretical_current_stock_share_content"] == Decimal("25")
        assert row["theoretical_current_stock_order_content"] == Decimal("0")

    def test_each_storage_keeps_what_is_packed_from_it(self, short_term_storage):
        """The packing takes 15 KG from the cold room and 45 from the
        short-term storage, where 15 of the harvested 60 stay free."""
        article = ShareArticleFactory()
        _left_over_on_sunday(article, StorageFactory(), "15")
        _plan_share_line(article, "60", harvested_on=MONDAY, packed_on=TUESDAY)
        _plan_order_line(article, "20", harvested_on=TUESDAY, packed_on=WEDNESDAY)

        row = _listed("harvest", TUESDAY)

        assert row["theoretical_current_stock"] == Decimal("15")

    def test_shares_planned_from_stock_keep_it(self, short_term_storage):
        """Friday's shares have no forecast and take the 10 KG left over, so
        Tuesday's harvest for other shares can't count on them."""
        article = ShareArticleFactory()
        _left_over_on_sunday(article, short_term_storage, "10")
        _plan_share_line(article, "60", harvested_on=TUESDAY, packed_on=THURSDAY)
        _plan_share_line(article, "10", packed_on=FRIDAY)

        row = _listed("harvest", TUESDAY)

        assert row["theoretical_harvest_amount"] == Decimal("60")
        assert row["theoretical_current_stock"] == Decimal("0")

    def test_next_weeks_packing_on_the_same_weekday_keeps_nothing(
        self, short_term_storage
    ):
        """Shares without a forecast packed seven days after the list's day are
        the next list's: one day more would leave nothing of the 10 KG."""
        article = ShareArticleFactory()
        _left_over_on_sunday(article, short_term_storage, "10")
        _plan_share_line(article, "60", harvested_on=TUESDAY, packed_on=THURSDAY)
        _plan_share_line(
            article, "10", packed_on=TUESDAY, delivered=(WEEK + 1, TUESDAY)
        )

        row = _listed("harvest", TUESDAY)

        assert row["theoretical_current_stock"] == Decimal("10")

    @pytest.mark.parametrize(
        ("processing", "model"),
        [("washing", "washamount"), ("cleaning", "cleanamount")],
    )
    def test_a_second_washing_or_cleaning_day(
        self, short_term_storage, long_term_storage, processing, model
    ):
        """Washed on Tuesday for Thursday's packing, 60 KG wait in the
        short-term storage, and Wednesday's list for an order leaves them alone.

        The 10 KG unwashed in the long-term storage are the smaller stock, and
        the packing takes the washed goods all the same."""
        article = ShareArticleFactory()
        _left_over_on_sunday(article, long_term_storage, "10")
        _plan_two_processing_days(article, processing)

        row = _listed(model, WEDNESDAY)

        assert row[f"theoretical_{model}_amount"] == Decimal("20")
        assert row["theoretical_current_stock"] == Decimal("0")

    @pytest.mark.parametrize(
        ("processing", "model"),
        [("washing", "washamount"), ("cleaning", "cleanamount")],
    )
    def test_washed_or_cleaned_goods_left_over_are_taken_off(
        self, short_term_storage, long_term_storage, processing, model
    ):
        """10 KG washed last week lie beside the 60 KG for Thursday's packing;
        nothing unwashed is left in the long-term storage."""
        article = ShareArticleFactory()
        _left_over_on_sunday(article, short_term_storage, "10")
        _plan_two_processing_days(article, processing)

        row = _listed(model, WEDNESDAY)

        assert row["theoretical_current_stock"] == Decimal("10")

    @pytest.mark.parametrize(
        ("processing", "model"),
        [("washing", "washamount"), ("cleaning", "cleanamount")],
    )
    def test_next_weeks_washing_or_cleaning_is_asked_for_in_full(
        self, short_term_storage, long_term_storage, processing, model
    ):
        """Of 100 KG unwashed 60 are washed and packed this week. The 40 left
        are still unwashed and come off no washing list."""
        article = ShareArticleFactory()
        _left_over_on_sunday(article, long_term_storage, "100")
        line = {processing: True}
        _plan_share_line(article, "60", packed_on=THURSDAY, **line)
        _plan_share_line(
            article, "60", packed_on=THURSDAY, delivered=(WEEK + 1, THURSDAY), **line
        )

        row = _listed(model, TUESDAY, week=WEEK + 1)

        assert row[f"theoretical_{model}_amount"] == Decimal("60")
        assert row["theoretical_current_stock"] == Decimal("0")

    def test_without_a_long_term_storage_the_days_goods_are_still_to_wash(
        self, short_term_storage
    ):
        """Monday's harvest lies unwashed in the short-term storage until it is
        washed on Tuesday, and doesn't count as washed."""
        Storage.objects.filter(is_long_term_harvest_storage=True).update(
            is_long_term_harvest_storage=False
        )
        _plan_share_line(
            ShareArticleFactory(),
            "10",
            harvested_on=MONDAY,
            packed_on=WEDNESDAY,
            washing=True,
        )

        row = _listed("washamount", TUESDAY)

        assert row["theoretical_washamount_amount"] == Decimal("10")
        assert row["theoretical_current_stock"] == Decimal("0")

    def test_the_purchase_list_takes_off_the_whole_stock(self, short_term_storage):
        """Next Tuesday's shares, packed this Friday, are bought only next week
        and would keep the 10 KG on any other list."""
        article = ShareArticleFactory(is_purchased=True)
        _left_over_on_sunday(article, short_term_storage, "10")
        _plan_share_line(article, "60", packed_on=THURSDAY)
        _plan_share_line(article, "10", packed_on=FRIDAY, delivered=(WEEK + 1, TUESDAY))
        assert MovementShareArticle.objects.filter(
            movement_type="SHARECONTENT", date__date=datetime.date(2026, 4, 10)
        ).exists()

        row = _listed("purchase", TUESDAY)

        assert row["theoretical_purchase_amount"] == Decimal("60")
        assert row["theoretical_current_stock"] == Decimal("10")

    def test_the_queries_dont_grow_with_the_articles(self, short_term_storage):
        """Every article has 10 KG in stock that are all packed on Thursday."""

        def plan_from_stock():
            article = ShareArticleFactory()
            _left_over_on_sunday(article, short_term_storage, "10")
            _plan_share_line(article, "10", packed_on=THURSDAY)
            return article

        def read():
            with CaptureQueriesContext(connection) as queries:
                stock_map = DocumentationSummaryService._get_theoretical_stock_map(
                    "harvest", YEAR, WEEK, TUESDAY, None, Harvest.objects
                )
            return len(queries), stock_map

        articles = [plan_from_stock()]
        queries_for_one, _ = read()
        articles += [plan_from_stock() for _ in range(4)]
        queries_for_five, stock_map = read()

        for article in articles:
            stock = stock_map[(article.pk, "KG", "M", short_term_storage.pk)]
            assert stock["theoretical_current_stock"] == Decimal("0")
        assert queries_for_five == queries_for_one


# ─────────────────────────────────────────────────────────────────────────────
# PlanningShareContentBase variation counts must EXCLUDE jokers
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestPlanningVariationCountsExcludeJokers:
    """The frontend ``PlanningShareContentBase`` page reads variation totals
    from ``ShareTypeVariationAmountsForPlanningView``, which delegates to
    ``batch_get_physical_variation_totals_for_week``. That helper filters
    ``ShareDelivery.objects.filter(joker_taken=False, ...)`` so the displayed
    count must reflect only "real" (non-joker) deliveries.
    """

    def _make_subscription(self, *, variation, station_day, quantity):
        member = MemberFactory()
        return SubscriptionFactory(
            member=member,
            share_type_variation=variation,
            payment_cycle=PaymentCycleFactory(),
            default_delivery_station_day=station_day,
            quantity=quantity,
        )

    def test_joker_deliveries_are_excluded(self, tenant):
        variation = ShareTypeVariationFactory()
        sdd = SharesDeliveryDayFactory(day_number=DELIVERY_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=sdd, tour_number=1)

        share = ShareFactory(
            year=YEAR,
            delivery_week=WEEK,
            delivery_day=sdd,
            share_type_variation=variation,
        )

        # 3 normal deliveries (qty 2 each) → contribute 6 to the count
        for _ in range(3):
            sub = self._make_subscription(
                variation=variation, station_day=station_day, quantity=2
            )
            sd = ShareDeliveryFactory(
                share=share, delivery_station_day=station_day, joker_taken=False
            )
            sd.subscription = sub
            sd.save()

        # 2 joker deliveries (qty 5 each) → must NOT be counted
        for _ in range(2):
            sub = self._make_subscription(
                variation=variation, station_day=station_day, quantity=5
            )
            sd = ShareDeliveryFactory(
                share=share, delivery_station_day=station_day, joker_taken=True
            )
            sd.subscription = sub
            sd.save()

        totals = batch_get_physical_variation_totals_for_week(
            [variation], year=YEAR, delivery_week=WEEK
        )

        basic_count = totals["basic"].get((sdd.pk, variation.pk), 0)
        # 3 deliveries × subscription quantity 2 = 6 (no jokers)
        assert basic_count == 6, (
            f"Joker deliveries leaked into planning count: got {basic_count}, "
            "expected 6 (only the 3 real deliveries × qty 2)."
        )


@pytest.mark.django_db
class TestPhysicalVariationTotalsQueryCount:
    """``get_physical_share_type_variation_totals`` must aggregate demand in a
    constant number of queries — ONE ShareDelivery scan total, not one scan
    per physical variation (a per-variation loop would be N+1)."""

    def _seed(self, sdd, station_day, n_variations: int) -> None:
        for _ in range(n_variations):
            # Variations share the single open HARVEST_SHARE ShareType but the
            # factory cycles ``size`` per call, so the (share_type, size)
            # uniqueness constraint never trips (n_variations stays <= 9).
            variation = ShareTypeVariationFactory()
            share = ShareFactory(
                year=YEAR,
                delivery_week=WEEK,
                delivery_day=sdd,
                share_type_variation=variation,
            )
            sub = SubscriptionFactory(
                member=MemberFactory(),
                share_type_variation=variation,
                payment_cycle=PaymentCycleFactory(),
                default_delivery_station_day=station_day,
                quantity=2,
            )
            share_delivery = ShareDeliveryFactory(
                share=share, delivery_station_day=station_day, joker_taken=False
            )
            share_delivery.subscription = sub
            share_delivery.save()

    @staticmethod
    def _share_delivery_selects(ctx: CaptureQueriesContext) -> int:
        return sum(
            1
            for q in ctx.captured_queries
            if '"commissioning_sharedelivery"' in q["sql"].lower()
            and q["sql"].lstrip().lower().startswith("select")
        )

    def test_demand_scan_constant_in_variation_count(self, tenant):
        # One shared delivery day / station day — two SharesDeliveryDay rows
        # with the same day_number trip the TimeBoundMixin overlap check.
        sdd = SharesDeliveryDayFactory(day_number=DELIVERY_DAY)
        station_day = DeliveryStationDayFactory(delivery_day=sdd, tour_number=1)

        self._seed(sdd, station_day, 2)
        with CaptureQueriesContext(connection) as ctx_small:
            res_small = get_physical_share_type_variation_totals(
                year=YEAR, delivery_week=WEEK
            )
        small = self._share_delivery_selects(ctx_small)

        self._seed(sdd, station_day, 4)  # 6 physical variations total now
        with CaptureQueriesContext(connection) as ctx_large:
            res_large = get_physical_share_type_variation_totals(
                year=YEAR, delivery_week=WEEK
            )
        large = self._share_delivery_selects(ctx_large)

        # Correctness: one delivery × subscription quantity 2 per variation.
        assert len(res_small) == 2
        assert len(res_large) == 6
        assert all(r["total_quantity"] == 2 for r in res_large)

        # Perf: a single ShareDelivery aggregation regardless of variation
        # count (not one scan per variation).
        assert small == 1, f"expected 1 ShareDelivery scan, got {small}"
        assert large == 1, (
            f"ShareDelivery scanned per variation: {large} scans for 6 "
            "variations — expected 1."
        )
