"""The planned contents a station gets for the weeks its station day newly covers.

The clock stands on Monday 2 February 2026, the first day of ISO week 6: week 5
is past, weeks 10 and 40 are ahead.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
import time_machine
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.commissioning.models import (
    DefaultShareContent,
    Share,
    ShareContent,
    TheoreticalHarvest,
)
from apps.commissioning.services.recompute import recompute_shares
from apps.commissioning.services.share_content_service import ShareContentService
from apps.commissioning.services.share_import_service import (
    ParsedRow,
    ShareImportService,
)
from apps.commissioning.services.station_day_planning import plan_newly_covered_weeks
from apps.commissioning.tests.demand_modes import (
    DEMAND_MODES,
    IMPORT_MODES,
    add_demand,
    booked,
    import_batch,
    use_demand_mode,
)
from apps.commissioning.tests.factories import (
    DefaultShareContentFactory,
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ForecastFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareContentFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
    StorageFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2026
PAST_WEEK = 5
THIS_WEEK = 6
WEEK = 10
FUTURE_WEEK = 40
# The Monday of week 9 and the Sunday before it.
MOVE = datetime.date(2026, 2, 23)
BEFORE_THE_MOVE = datetime.date(2026, 2, 22)


@pytest.fixture(autouse=True)
def _frozen_clock():
    with time_machine.travel(datetime.datetime(2026, 2, 2, 12, 0), tick=False):
        yield


@pytest.fixture
def wednesday(tenant):
    return SharesDeliveryDayFactory(day_number=2)


@pytest.fixture
def thursday(tenant):
    return SharesDeliveryDayFactory(
        day_number=3, default_harvesting_day=2, default_packing_day=3
    )


@pytest.fixture
def size(tenant):
    return ShareTypeVariationFactory(size="M")


@pytest.fixture
def carrots(tenant):
    return ShareArticleFactory(name="Carrots")


@pytest.fixture
def leek(tenant):
    return ShareArticleFactory(name="Leek")


def _plan(station_day, size, amounts, week=WEEK, **fields):
    """``amounts``, by article, planned for one share at ``station_day``."""
    share, _ = Share.get_or_create_for_delivery(
        year=YEAR,
        delivery_week=week,
        delivery_day=station_day.delivery_day,
        share_type_variation=size,
    )
    return [
        ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station=station_day.delivery_station,
            amount=amount and Decimal(amount),
            **fields,
        )
        for article, amount in amounts.items()
    ]


def _planned(station_day, size, week=WEEK):
    """The station's amounts of one share on the station day's delivery day."""
    return {
        content.share_article: content.amount
        for content in ShareContent.objects.filter(
            share__year=YEAR,
            share__delivery_week=week,
            share__delivery_day=station_day.delivery_day,
            share__share_type_variation=size,
            delivery_station=station_day.delivery_station,
        ).select_related("share_article")
    }


def _long_term(size, article, amount, week=WEEK):
    return DefaultShareContentFactory(
        year=YEAR,
        delivery_week=week,
        share_type_variation=size,
        share_article=article,
        amount=Decimal(amount),
    )


class TestTheOtherStationsPlan:
    def test_the_plan_all_hold_is_copied_with_its_details(
        self, wednesday, size, carrots, leek
    ):
        backup = ShareArticleFactory()
        seller = ResellerFactory()
        forecast = ForecastFactory(year=YEAR, delivery_week=WEEK, share_article=carrots)
        for station_day in DeliveryStationDayFactory.create_batch(
            2, delivery_day=wednesday
        ):
            _plan(
                station_day,
                size,
                {carrots: "2"},
                note="with tops",
                washing=True,
                seller=seller,
                forecast=forecast,
                kg_per_piece=Decimal("0.250"),
                price_per_unit=Decimal("1.90"),
                packing_station=3,
                backup_share_article=backup,
                backup_unit="PCS",
                backup_amount=Decimal("1"),
            )
            _plan(station_day, size, {leek: "0.5"})
        joining = DeliveryStationDayFactory(delivery_day=wednesday)

        assert plan_newly_covered_weeks(joining) == 2

        assert _planned(joining, size) == {carrots: 2, leek: Decimal("0.5")}
        copied = ShareContent.objects.get(
            delivery_station=joining.delivery_station, share_article=carrots
        )
        assert copied.note == "with tops"
        assert copied.washing is True
        assert copied.seller == seller
        assert copied.forecast == forecast
        assert copied.kg_per_piece == Decimal("0.250")
        assert copied.price_per_unit == Decimal("1.90")
        assert copied.packing_station == 3
        assert copied.backup_share_article == backup
        assert copied.backup_unit == "PCS"
        assert copied.backup_amount == 1

    def test_it_comes_before_the_long_term_plan(self, wednesday, size, carrots, leek):
        """The week was changed at every station, and the leek left out."""
        _long_term(size, carrots, "3")
        _long_term(size, leek, "1")
        for station_day in DeliveryStationDayFactory.create_batch(
            2, delivery_day=wednesday
        ):
            _plan(station_day, size, {carrots: "2"})
        joining = DeliveryStationDayFactory(delivery_day=wednesday)

        plan_newly_covered_weeks(joining)

        assert _planned(joining, size) == {carrots: 2}

    @pytest.mark.parametrize("has_long_term_plan", [True, False])
    def test_where_the_stations_differ_the_long_term_plan_holds(
        self, wednesday, size, carrots, has_long_term_plan
    ):
        if has_long_term_plan:
            _long_term(size, carrots, "3")
        for amount in ("2", "2", "1"):
            _plan(
                DeliveryStationDayFactory(delivery_day=wednesday),
                size,
                {carrots: amount},
            )
        joining = DeliveryStationDayFactory(delivery_day=wednesday)

        plan_newly_covered_weeks(joining)

        assert _planned(joining, size) == ({carrots: 3} if has_long_term_plan else {})

    def test_stations_that_dont_deliver_that_week_dont_count(
        self, wednesday, size, carrots
    ):
        _plan(DeliveryStationDayFactory(delivery_day=wednesday), size, {carrots: "2"})
        _plan(
            DeliveryStationDayFactory(
                delivery_day=wednesday, valid_until=BEFORE_THE_MOVE
            ),
            size,
            {carrots: "5"},
        )
        _plan(
            DeliveryStationDayFactory(
                delivery_day=wednesday,
                delivery_station=DeliveryStationFactory(is_active=False),
            ),
            size,
            {carrots: "6"},
        )
        joining = DeliveryStationDayFactory(delivery_day=wednesday)

        plan_newly_covered_weeks(joining)

        assert _planned(joining, size) == {carrots: 2}

    def test_rows_without_an_amount_are_no_plan(self, wednesday, size, carrots, leek):
        _long_term(size, carrots, "3")
        _plan(
            DeliveryStationDayFactory(delivery_day=wednesday),
            size,
            {carrots: None, leek: "0"},
        )
        joining = DeliveryStationDayFactory(delivery_day=wednesday)

        plan_newly_covered_weeks(joining)

        assert _planned(joining, size) == {carrots: 3}

    @pytest.mark.parametrize("finalized", [True, False])
    def test_a_finalized_week_stays_finalized(
        self, wednesday, size, carrots, user, finalized
    ):
        carrots.percentage_added_to_commissioning_list_packing = 4
        carrots.percentage_added_to_bulk_packing_list = 5
        carrots.save()
        (source,) = _plan(
            DeliveryStationDayFactory(delivery_day=wednesday), size, {carrots: "2"}
        )
        if finalized:
            source.finalize(user=user)
            source.refresh_from_db()
        joining = DeliveryStationDayFactory(delivery_day=wednesday)

        plan_newly_covered_weeks(joining)

        copied = ShareContent.objects.get(delivery_station=joining.delivery_station)
        assert copied.is_finalized is finalized
        assert copied.finalized_at == source.finalized_at
        assert copied.finalized_by == source.finalized_by
        assert copied.percentage_added_to_commissioning_list_packing == (
            4 if finalized else None
        )
        # Frozen on the source with its station's own percentage.
        assert copied.percentage_added_to_bulk_packing_list is None
        assert source.percentage_added_to_bulk_packing_list == (
            5 if finalized else None
        )

    def test_each_size_and_week_is_decided_on_its_own(
        self, wednesday, size, carrots, leek
    ):
        small = ShareTypeVariationFactory(size="S", share_type=size.share_type)
        planned = DeliveryStationDayFactory(delivery_day=wednesday)
        _plan(planned, size, {carrots: "2"})
        _plan(planned, size, {leek: "1"}, week=THIS_WEEK)
        _plan(planned, size, {carrots: "7"}, week=PAST_WEEK)
        joining = DeliveryStationDayFactory(delivery_day=wednesday)

        plan_newly_covered_weeks(joining)

        assert _planned(joining, size) == {carrots: 2}
        assert _planned(joining, size, week=THIS_WEEK) == {leek: 1}
        assert _planned(joining, size, week=PAST_WEEK) == {}
        assert _planned(joining, small) == {}

    def test_a_station_with_contents_of_its_own_keeps_just_those(
        self, wednesday, size, carrots, leek
    ):
        """Neither the others' leek nor the long-term plan's is added to a box
        whose carrots differ."""
        _long_term(size, leek, "1")
        _plan(
            DeliveryStationDayFactory(delivery_day=wednesday),
            size,
            {carrots: "2", leek: "1"},
        )
        reopened = DeliveryStationDayFactory(delivery_day=wednesday)
        _plan(reopened, size, {carrots: "1"})

        assert plan_newly_covered_weeks(reopened) == 0

        assert _planned(reopened, size) == {carrots: 1}

    def test_an_unfilled_row_of_the_stations_own_forecast_is_filled(
        self, wednesday, size, carrots, leek
    ):
        forecast = ForecastFactory(year=YEAR, delivery_week=WEEK, share_article=carrots)
        _plan(
            DeliveryStationDayFactory(delivery_day=wednesday),
            size,
            {carrots: "2", leek: "1"},
        )
        reopened = DeliveryStationDayFactory(delivery_day=wednesday)
        (unfilled,) = _plan(reopened, size, {carrots: None}, forecast=forecast)

        plan_newly_covered_weeks(reopened)

        assert _planned(reopened, size) == {carrots: 2, leek: 1}
        unfilled.refresh_from_db()
        assert unfilled.amount == 2
        assert unfilled.forecast == forecast

    def test_a_second_pickup_day_takes_its_days_plan(
        self, wednesday, thursday, size, carrots
    ):
        """Standalone, a station may deliver on several days of a week, each
        planned on its own."""
        station = DeliveryStationFactory()
        _plan(
            DeliveryStationDayFactory(delivery_day=thursday, delivery_station=station),
            size,
            {carrots: "5"},
        )
        _plan(DeliveryStationDayFactory(delivery_day=wednesday), size, {carrots: "2"})
        second_day = DeliveryStationDayFactory(
            delivery_day=wednesday, delivery_station=station, valid_from=MOVE
        )

        plan_newly_covered_weeks(second_day)

        assert _planned(second_day, size) == {carrots: 2}


class TestAMovedPickupDay:
    @staticmethod
    def _move(station_day, delivery_day, *, ended):
        if ended:
            station_day.valid_until = BEFORE_THE_MOVE
            station_day.save()
        return DeliveryStationDayFactory(
            delivery_day=delivery_day,
            delivery_station=station_day.delivery_station,
            valid_from=MOVE,
        )

    @pytest.fixture(
        params=[("standalone", True), ("tapir", True), ("tapir", False)],
        ids=["standalone", "host", "host, old day still open"],
    )
    def old_day_ended(self, request, settings):
        settings.JASMIN_HOST, ended = request.param
        return ended

    def test_the_station_keeps_its_own_plan(
        self, wednesday, thursday, size, carrots, old_day_ended
    ):
        _long_term(size, carrots, "3")
        _plan(DeliveryStationDayFactory(delivery_day=wednesday), size, {carrots: "2"})
        left = DeliveryStationDayFactory(delivery_day=thursday)
        _plan(left, size, {carrots: "5"})

        moved = self._move(left, wednesday, ended=old_day_ended)
        plan_newly_covered_weeks(moved)

        assert _planned(moved, size) == {carrots: 5}
        # What lies on the day it left stays, for a move back.
        assert _planned(left, size) == {carrots: 5}

    def test_stations_moving_one_after_another_each_keep_their_own(
        self, wednesday, thursday, size, carrots, settings
    ):
        """The first one's plan is the only one on the new day when the second
        arrives, and all old station days are still open."""
        settings.JASMIN_HOST = "tapir"
        amounts = ("1", "2", "5")
        left = DeliveryStationDayFactory.create_batch(3, delivery_day=thursday)
        for station_day, amount in zip(left, amounts, strict=True):
            _plan(station_day, size, {carrots: amount})

        moved = []
        for station_day in left:
            moved.append(self._move(station_day, wednesday, ended=False))
            plan_newly_covered_weeks(moved[-1])

        assert [_planned(station_day, size) for station_day in moved] == [
            {carrots: Decimal(amount)} for amount in amounts
        ]

    def test_of_several_days_the_one_left_last_counts(
        self, wednesday, thursday, size, carrots, settings
    ):
        """Moved to Tuesday and back: the reopened Thursday started first."""
        settings.JASMIN_HOST = "tapir"
        tuesday = SharesDeliveryDayFactory(day_number=1)
        station = DeliveryStationFactory()
        for delivery_day, valid_from, valid_until, amount in (
            (thursday, datetime.date(2026, 1, 5), None, "5"),
            (tuesday, datetime.date(2026, 1, 12), BEFORE_THE_MOVE, "1"),
        ):
            _plan(
                DeliveryStationDayFactory(
                    delivery_day=delivery_day,
                    delivery_station=station,
                    valid_from=valid_from,
                    valid_until=valid_until,
                ),
                size,
                {carrots: amount},
            )
        moved = DeliveryStationDayFactory(
            delivery_day=wednesday, delivery_station=station, valid_from=MOVE
        )

        plan_newly_covered_weeks(moved)

        assert _planned(moved, size) == {carrots: 5}

    @pytest.mark.parametrize("left_until", [BEFORE_THE_MOVE, None])
    def test_of_days_left_together_the_newer_one_counts_in_every_week(
        self, wednesday, size, carrots, settings, left_until
    ):
        settings.JASMIN_HOST = "tapir"
        station = DeliveryStationFactory()
        weeks = range(WEEK, WEEK + 6)
        for day_number, valid_from, amount in (
            (3, datetime.date(2026, 1, 5), "1"),
            (1, datetime.date(2026, 1, 12), "5"),
        ):
            left = DeliveryStationDayFactory(
                delivery_day=SharesDeliveryDayFactory(day_number=day_number),
                delivery_station=station,
                valid_from=valid_from,
                valid_until=left_until,
            )
            for week in weeks:
                _plan(left, size, {carrots: amount}, week=week)
        moved = DeliveryStationDayFactory(
            delivery_day=wednesday, delivery_station=station, valid_from=MOVE
        )

        plan_newly_covered_weeks(moved)

        assert [_planned(moved, size, week=week) for week in weeks] == [
            {carrots: 5}
        ] * len(weeks)

    def test_the_first_station_on_a_new_weekday_brings_its_shares(
        self, wednesday, thursday, size, carrots, settings
    ):
        settings.JASMIN_HOST = "tapir"
        left = DeliveryStationDayFactory(delivery_day=wednesday)
        _plan(left, size, {carrots: "5"})

        moved = self._move(left, thursday, ended=False)
        plan_newly_covered_weeks(moved)

        share = Share.objects.get(delivery_day=thursday)
        assert (share.year, share.delivery_week) == (YEAR, WEEK)
        assert share.harvesting_day == 2
        assert share.packing_day == 3
        assert _planned(moved, size) == {carrots: 5}


class TestTheWeeksNewlyCovered:
    def test_weeks_the_row_before_it_covered_are_left_alone(
        self, wednesday, size, carrots, leek
    ):
        """An article left empty at the station stays empty."""
        planned = DeliveryStationDayFactory(delivery_day=wednesday)
        station_day = DeliveryStationDayFactory(
            delivery_day=wednesday, valid_until=datetime.date(2026, 3, 8)
        )
        for week in (WEEK, WEEK + 1):
            _plan(planned, size, {carrots: "2"}, week=week)
        before = type(station_day).objects.get(pk=station_day.pk)
        station_day.valid_until = None
        station_day.save()

        plan_newly_covered_weeks(station_day, before=before)

        assert _planned(station_day, size, week=WEEK) == {}
        assert _planned(station_day, size, week=WEEK + 1) == {carrots: 2}


class TestTheLongTermPlan:
    """Where nothing is planned for a share yet, the long-term plan comes."""

    @pytest.fixture
    def station_day(self, wednesday):
        return DeliveryStationDayFactory(delivery_day=wednesday)

    def _content(self, station_day):
        return ShareContent.objects.get(
            share__delivery_week=FUTURE_WEEK,
            delivery_station=station_day.delivery_station,
        )

    def test_it_comes_for_a_future_week(self, station_day, size, carrots):
        _long_term(size, carrots, "3", week=FUTURE_WEEK)

        assert plan_newly_covered_weeks(station_day) == 1

        content = self._content(station_day)
        assert content.amount == 3
        assert content.unit == "KG"
        assert content.share.delivery_day_id == station_day.delivery_day_id
        assert content.share.share_type_variation_id == size.id
        # Its day fields are filled, so the day's packing lists find it.
        assert content.share.packing_day == 2
        assert content.packing_station == 1

    def test_it_packs_at_the_articles_own_packing_station(
        self, station_day, size, carrots
    ):
        carrots.default_packing_station = 2
        carrots.save(update_fields=["default_packing_station"])
        _long_term(size, carrots, "3", week=FUTURE_WEEK)

        plan_newly_covered_weeks(station_day)

        assert self._content(station_day).packing_station == 2

    def test_it_keeps_the_articles_piece_weight(self, station_day, size, carrots):
        carrots.kg_per_piece_M = Decimal("0.300")
        carrots.save(update_fields=["kg_per_piece_M"])
        _long_term(size, carrots, "3", week=FUTURE_WEEK)
        DefaultShareContent.objects.update(unit="PCS")

        plan_newly_covered_weeks(station_day)

        assert self._content(station_day).kg_per_piece == Decimal("0.300")

    def test_a_past_week_is_left_out(self, station_day, size, carrots):
        _long_term(size, carrots, "3", week=PAST_WEEK)

        assert plan_newly_covered_weeks(station_day) == 0
        assert not ShareContent.objects.exists()

    def test_a_week_after_the_station_days_end_is_left_out(
        self, wednesday, size, carrots
    ):
        _long_term(size, carrots, "3", week=FUTURE_WEEK)
        station_day = DeliveryStationDayFactory(
            delivery_day=wednesday, valid_until=datetime.date(2026, 6, 28)
        )

        assert plan_newly_covered_weeks(station_day) == 0

    def test_a_size_not_running_that_week_is_left_out(self, station_day, carrots):
        size = ShareTypeVariationFactory(valid_until=datetime.date(2026, 8, 30))
        _long_term(size, carrots, "3", week=FUTURE_WEEK)

        assert plan_newly_covered_weeks(station_day) == 0
        assert not Share.objects.filter(share_type_variation=size).exists()

    def test_a_second_run_adds_nothing(self, station_day, size, carrots):
        _long_term(size, carrots, "3", week=FUTURE_WEEK)

        assert plan_newly_covered_weeks(station_day) == 1
        assert plan_newly_covered_weeks(station_day) == 0

        assert self._content(station_day).amount == 3

    def test_it_links_the_weeks_forecast(self, station_day, size, carrots):
        forecast = ForecastFactory(
            year=YEAR, delivery_week=FUTURE_WEEK, share_article=carrots
        )
        _long_term(size, carrots, "3", week=FUTURE_WEEK)

        plan_newly_covered_weeks(station_day)

        assert self._content(station_day).forecast == forecast

    def test_without_a_forecast_it_links_none(self, station_day, size, carrots):
        _long_term(size, carrots, "3", week=FUTURE_WEEK)

        plan_newly_covered_weeks(station_day)

        assert self._content(station_day).forecast is None

    def test_a_forecast_of_another_week_or_unit_is_not_linked(
        self, station_day, size, carrots
    ):
        ForecastFactory(year=YEAR, delivery_week=FUTURE_WEEK + 1, share_article=carrots)
        ForecastFactory(
            year=YEAR, delivery_week=FUTURE_WEEK, share_article=carrots, unit="PCS"
        )
        _long_term(size, carrots, "3", week=FUTURE_WEEK)

        plan_newly_covered_weeks(station_day)

        assert self._content(station_day).forecast is None


@pytest.fixture(params=DEMAND_MODES)
def demand_mode(request, tenant, settings):
    use_demand_mode(request.param, tenant, settings)
    StorageFactory(is_short_term_harvest_storage=True)
    return request.param


def test_demand_already_at_the_station_is_booked(wednesday, size, carrots, demand_mode):
    """A station day moved earlier or reopened may find demand in the weeks it
    gains."""
    _plan(DeliveryStationDayFactory(delivery_day=wednesday), size, {carrots: "2"})
    reopened = DeliveryStationDayFactory(delivery_day=wednesday)
    add_demand(demand_mode, reopened, size, WEEK, 3)

    plan_newly_covered_weeks(reopened)

    assert booked(delivery_station=reopened.delivery_station) == 6


def test_the_long_term_plans_harvest_is_planned(wednesday, size, carrots, demand_mode):
    ForecastFactory(year=YEAR, delivery_week=WEEK, share_article=carrots)
    _long_term(size, carrots, "2")
    joining = DeliveryStationDayFactory(delivery_day=wednesday)
    add_demand(demand_mode, joining, size, WEEK, 3)

    plan_newly_covered_weeks(joining)

    assert TheoreticalHarvest.objects.filter(
        share_content__delivery_station=joining.delivery_station
    ).exists()


@pytest.mark.parametrize("mode", IMPORT_MODES)
class TestWithTheImportedDemand:
    """The station day comes first and the week's demand after it."""

    @pytest.fixture(autouse=True)
    def _demand_mode(self, mode, tenant, settings):
        use_demand_mode(mode, tenant, settings)
        StorageFactory(is_short_term_harvest_storage=True)

    @staticmethod
    def _import(size, *station_days):
        """One share of ``size`` at each station day, and no other demand."""
        ShareImportService.apply(
            import_batch(WEEK),
            [
                ParsedRow(
                    row_number=number,
                    year=YEAR,
                    delivery_week=WEEK,
                    variation_id=size.pk,
                    delivery_station_day_id=station_day.pk,
                    quantity=1,
                )
                for number, station_day in enumerate(station_days, start=1)
            ],
            applied_by=None,
        )

    def test_a_new_station_takes_its_amount_from_stock(
        self, wednesday, size, carrots, mode
    ):
        station_days = DeliveryStationDayFactory.create_batch(2, delivery_day=wednesday)
        for station_day in station_days:
            _plan(station_day, size, {carrots: "1"})
            add_demand(mode, station_day, size, WEEK, 1)
        recompute_shares(Share.objects.values_list("pk", flat=True))
        assert booked(share_article=carrots) == 2

        joining = DeliveryStationDayFactory(delivery_day=wednesday)
        plan_newly_covered_weeks(joining)
        assert booked(share_article=carrots) == 2

        for _ in range(2):
            self._import(size, *station_days, joining)
            assert booked(share_article=carrots) == 3

    def test_a_moved_station_takes_it_on_the_new_day_only(
        self, wednesday, thursday, size, carrots, mode
    ):
        left = DeliveryStationDayFactory(delivery_day=thursday)
        _plan(left, size, {carrots: "5"})
        add_demand(mode, left, size, WEEK, 1)
        recompute_shares(Share.objects.values_list("pk", flat=True))
        assert booked(share__delivery_day=thursday) == 5
        left.valid_until = BEFORE_THE_MOVE
        left.save()

        moved = DeliveryStationDayFactory(
            delivery_day=wednesday,
            delivery_station=left.delivery_station,
            valid_from=MOVE,
        )
        plan_newly_covered_weeks(moved)
        self._import(size, moved)

        assert booked(share__delivery_day=thursday) == 0
        assert booked(share__delivery_day=wednesday) == 5


def test_the_week_still_reads_finalized(wednesday, size, carrots, user):
    (source,) = _plan(
        DeliveryStationDayFactory(delivery_day=wednesday), size, {carrots: "2"}
    )
    source.finalize(user=user)

    plan_newly_covered_weeks(DeliveryStationDayFactory(delivery_day=wednesday))

    (row,) = ShareContentService().get_share_content_for_week(
        YEAR, WEEK, share_option="HARVEST_SHARE"
    )
    assert row["is_finalized"] is True


def test_the_queries_dont_grow_with_the_contents(wednesday, size):
    planned = DeliveryStationDayFactory(delivery_day=wednesday)
    counts = []
    for articles in (2, 10):
        _plan(
            planned,
            size,
            {article: "1" for article in ShareArticleFactory.create_batch(articles)},
            week=WEEK + articles,
        )
        joining = DeliveryStationDayFactory(delivery_day=wednesday)
        with CaptureQueriesContext(
            connection,
        ) as queries:
            plan_newly_covered_weeks(joining)
        assert len(_planned(joining, size, week=WEEK + articles)) == articles
        counts.append(len(queries))

    assert counts[0] == counts[1]
