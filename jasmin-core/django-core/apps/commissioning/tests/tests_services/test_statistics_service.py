"""Tests for statistics (historical share variation averages)."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from apps.commissioning.models import (
    DeliveryStationDay,
    Share,
    ShareTypeVariationTargetWeight,
)
from apps.commissioning.services.statistics import (
    calculate_historical_share_type_variation_averages,
    calculate_target_weight_share_type_variation_averages,
)
from apps.commissioning.services.target_weights import TargetWeights
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
    ShareTypeVariationTargetWeightFactory,
)


# ---------------------------------------------------------------------------
# calculate_historical_share_type_variation_averages (multiple)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCalculateHistoricalAveragesMultiple:
    def test_combines_multiple_variations(self, tenant):
        v1 = ShareTypeVariationFactory()
        v2 = ShareTypeVariationFactory()

        result = calculate_historical_share_type_variation_averages(
            [v1.pk, v2.pk], 2026, 15
        )
        # With no data, should return empty
        assert result == {}

    def test_skips_nonexistent_variations(self, tenant):
        result = calculate_historical_share_type_variation_averages([999999], 2026, 15)
        assert result == {}


@pytest.mark.django_db
class TestHistoricalAveragesFigures:
    """The averages at their three levels: per station the mean over the weeks
    it received the variation of that week's kilos, per tour and per day each
    week's mean over the stations that received it, averaged over the weeks."""

    def test_averages_the_stations_of_a_tour_and_of_the_day(self, tenant):
        day = SharesDeliveryDayFactory(day_number=2)
        station_a = DeliveryStationDayFactory(delivery_day=day, tour_number=1)
        station_b = DeliveryStationDayFactory(delivery_day=day, tour_number=1)
        station_c = DeliveryStationDayFactory(delivery_day=day, tour_number=2)
        # A station without a station-day on this day, so on no tour of it.
        station_d = DeliveryStationFactory()
        variation = ShareTypeVariationFactory()
        article = ShareArticleFactory(
            kg_per_piece_M=Decimal("0.500"), kg_per_bunch_S=Decimal("0.200")
        )

        def content(year_week, delivery_station, amount, unit="KG", size="M"):
            share, _ = Share.objects.get_or_create(
                year=year_week[0],
                delivery_week=year_week[1],
                delivery_day=day,
                share_type_variation=variation,
            )
            ShareContentFactory(
                share=share,
                share_article=article,
                delivery_station=delivery_station,
                amount=Decimal(amount),
                unit=unit,
                size=size,
            )

        # Week 10: station A gets 5 kg, 2 pieces of 0.5 kg and 3 litres (no
        # weight), station B 3 bunches of 0.2 kg. Week 11: A 4 kg, C 10 kg.
        content((2025, 10), station_a.delivery_station, "5")
        content((2025, 10), station_a.delivery_station, "2", unit="PCS")
        content((2025, 10), station_a.delivery_station, "3", unit="L")
        content((2025, 10), station_b.delivery_station, "3", unit="BUNCH", size="S")
        content((2025, 11), station_a.delivery_station, "4")
        content((2025, 11), station_c.delivery_station, "10")
        content((2025, 11), station_d, "2")
        # Neither counts: the current week, and a year past ``years_back``.
        content((2026, 15), station_a.delivery_station, "90")
        content((2023, 30), station_a.delivery_station, "90")

        result = calculate_historical_share_type_variation_averages(
            [variation.pk], 2026, 15
        )

        prefix = f"day_{day.pk}_variation_{variation.pk}"
        assert result == {
            f"{prefix}_station_{station_a.delivery_station_id}": 5.0,
            f"{prefix}_station_{station_b.delivery_station_id}": 0.6,
            f"{prefix}_station_{station_c.delivery_station_id}": 10.0,
            f"{prefix}_station_{station_d.pk}": 2.0,
            f"{prefix}_tour_1": 3.65,
            f"{prefix}_tour_2": 10.0,
            # Station D counts in the day, though in no tour.
            prefix: 4.32,
        }

    @pytest.mark.parametrize(("delivery_week", "tour_number"), [(15, 1), (16, 2)])
    def test_a_station_counts_on_the_tour_of_the_planned_week(
        self, tenant, delivery_week, tour_number
    ):
        """The tour edit applies from week 16 on: week 15 keeps the old tour."""
        day = SharesDeliveryDayFactory(day_number=2)
        station = DeliveryStationFactory()
        # The later row first, so that the order the rows are read in decides
        # nothing.
        DeliveryStationDayFactory(
            delivery_station=station,
            delivery_day=day,
            tour_number=2,
            valid_from=datetime.date(2026, 4, 13),
        )
        DeliveryStationDay.objects.bulk_create(
            [
                DeliveryStationDayFactory.build(
                    delivery_station=station,
                    delivery_day=day,
                    tour_number=1,
                    valid_until=datetime.date(2026, 4, 12),
                )
            ]
        )
        variation = ShareTypeVariationFactory()
        ShareContentFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=10,
                delivery_day=day,
                share_type_variation=variation,
            ),
            delivery_station=station,
            amount=Decimal("4"),
            unit="KG",
            size="M",
        )

        result = calculate_historical_share_type_variation_averages(
            [variation.pk], 2026, delivery_week
        )

        prefix = f"day_{day.pk}_variation_{variation.pk}"
        assert {key for key in result if "_tour_" in key} == {
            f"{prefix}_tour_{tour_number}"
        }

    def test_a_row_keeps_the_piece_weight_it_was_planned_with(self, tenant):
        day = SharesDeliveryDayFactory(day_number=2)
        station = DeliveryStationDayFactory(delivery_day=day, tour_number=1)
        variation = ShareTypeVariationFactory()
        article = ShareArticleFactory(kg_per_piece_M=Decimal("0.500"))
        share = ShareFactory(
            year=2025,
            delivery_week=10,
            delivery_day=day,
            share_type_variation=variation,
        )
        ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station=station.delivery_station,
            amount=Decimal("2"),
            unit="PCS",
            size="M",
            kg_per_piece=Decimal("0.300"),
        )

        result = calculate_historical_share_type_variation_averages(
            [variation.pk], 2026, 15
        )

        assert result[f"day_{day.pk}_variation_{variation.pk}"] == 0.6


def _window(valid_from, valid_until, weight):
    return ShareTypeVariationTargetWeight(
        share_type_variation_id="size",
        valid_from=valid_from,
        valid_until=valid_until,
        target_weight=Decimal(weight),
    )


class TestTargetWeightHeldSince:
    """A size's current target weight and the day it has held since."""

    def _held_since(self, *windows, on=datetime.date(2025, 10, 6)):
        return TargetWeights({"size": list(windows)}).held_since("size", on)

    def test_starts_with_the_window_of_the_day(self):
        assert self._held_since(
            _window(datetime.date(2025, 1, 6), datetime.date(2025, 9, 28), "2.5"),
            _window(datetime.date(2025, 9, 29), None, "3.0"),
        ) == (Decimal("3.0"), datetime.date(2025, 9, 29))

    def test_takes_in_the_windows_of_the_same_weight_directly_before(self):
        assert self._held_since(
            _window(datetime.date(2025, 1, 6), datetime.date(2025, 3, 30), "2.5"),
            _window(datetime.date(2025, 3, 31), datetime.date(2025, 6, 29), "3.0"),
            _window(datetime.date(2025, 6, 30), datetime.date(2025, 9, 28), "3.0"),
            _window(datetime.date(2025, 9, 29), None, "3.0"),
        ) == (Decimal("3.0"), datetime.date(2025, 3, 31))

    def test_a_gap_starts_the_weight_over(self):
        assert self._held_since(
            _window(datetime.date(2025, 1, 6), datetime.date(2025, 3, 30), "3.0"),
            _window(datetime.date(2025, 9, 29), None, "3.0"),
        ) == (Decimal("3.0"), datetime.date(2025, 9, 29))

    def test_none_without_a_weight_on_the_day(self):
        assert (
            self._held_since(
                _window(datetime.date(2025, 1, 6), datetime.date(2025, 3, 30), "3.0")
            )
            is None
        )


@pytest.mark.django_db
class TestTargetWeightAverages:
    """Each size's averages over the weeks since its current target weight
    began, a run of the same weight counting as one."""

    def test_averages_the_weeks_since_the_current_weight(self, tenant):
        day = SharesDeliveryDayFactory(day_number=2)
        station_day = DeliveryStationDayFactory(delivery_day=day, tour_number=1)
        weighed = ShareTypeVariationFactory()
        unweighed = ShareTypeVariationFactory()
        for valid_from, valid_until, weight in (
            (datetime.date(2025, 1, 6), datetime.date(2025, 3, 30), "2.5"),
            (datetime.date(2025, 3, 31), datetime.date(2025, 9, 28), "3.0"),
            (datetime.date(2025, 9, 29), None, "3.0"),
        ):
            ShareTypeVariationTargetWeightFactory(
                share_type_variation=weighed,
                valid_from=valid_from,
                valid_until=valid_until,
                target_weight=Decimal(weight),
            )

        def content(variation, year_week, amount):
            share, _ = Share.objects.get_or_create(
                year=year_week[0],
                delivery_week=year_week[1],
                delivery_day=day,
                share_type_variation=variation,
            )
            ShareContentFactory(
                share=share,
                delivery_station=station_day.delivery_station,
                amount=Decimal(amount),
                unit="KG",
                size="M",
            )

        # Week 10 is under the earlier weight, week 15 of 2026 the planned one.
        content(weighed, (2025, 10), "10")
        content(weighed, (2025, 20), "4")
        content(weighed, (2025, 45), "6")
        content(weighed, (2026, 15), "90")
        content(unweighed, (2025, 20), "8")

        result = calculate_target_weight_share_type_variation_averages(
            [weighed.pk, unweighed.pk], 2026, 15
        )

        prefix = f"day_{day.pk}_variation_{weighed.pk}"
        assert result == {
            "averages": {
                f"{prefix}_station_{station_day.delivery_station_id}": 5.0,
                f"{prefix}_tour_1": 5.0,
                prefix: 5.0,
            },
            "periods": [
                {
                    "share_type_variation": weighed.pk,
                    "target_weight": Decimal("3.000"),
                    "since": datetime.date(2025, 3, 31),
                    "weeks": 2,
                }
            ],
        }

    def test_a_weight_starting_in_the_planned_week_has_no_weeks_yet(self, tenant):
        weight = ShareTypeVariationTargetWeightFactory(
            valid_from=datetime.date(2026, 4, 6), target_weight=Decimal("3.0")
        )
        share = ShareFactory(
            year=2026,
            delivery_week=14,
            share_type_variation=weight.share_type_variation,
        )
        ShareContentFactory(share=share, amount=Decimal("5"), unit="KG")

        result = calculate_target_weight_share_type_variation_averages(
            [weight.share_type_variation_id], 2026, 15
        )

        assert result["averages"] == {}
        assert result["periods"] == [
            {
                "share_type_variation": weight.share_type_variation_id,
                "target_weight": Decimal("3.000"),
                "since": datetime.date(2026, 4, 6),
                "weeks": 0,
            }
        ]

    def test_reads_many_sizes_in_as_many_queries_as_one(self, tenant):
        day = SharesDeliveryDayFactory(day_number=2)
        station_day = DeliveryStationDayFactory(delivery_day=day, tour_number=1)

        def weighed_size():
            weight = ShareTypeVariationTargetWeightFactory(
                valid_from=datetime.date(2025, 9, 29)
            )
            share = ShareFactory(
                year=2025,
                delivery_week=45,
                delivery_day=day,
                share_type_variation=weight.share_type_variation,
            )
            ShareContentFactory(
                share=share,
                delivery_station=station_day.delivery_station,
                amount=Decimal("5"),
                unit="KG",
            )
            return weight.share_type_variation_id

        sizes = [weighed_size() for _ in range(6)]

        def queries_for(some_sizes):
            from django.db import connection
            from django.test.utils import CaptureQueriesContext

            with CaptureQueriesContext(connection) as context:
                calculate_target_weight_share_type_variation_averages(
                    some_sizes, 2026, 15
                )
            return len(context.captured_queries)

        assert queries_for(sizes) == queries_for(sizes[:1])

    def test_empty_without_target_weights(self, tenant):
        variation = ShareTypeVariationFactory()

        assert calculate_target_weight_share_type_variation_averages(
            [variation.pk], 2026, 15
        ) == {"averages": {}, "periods": []}


# ---------------------------------------------------------------------------
# Query-count regression lock
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestHistoricalAveragesQueryCount:
    """Adding variations must not add proportional queries: the whole batch is
    one ShareContent scan plus one tour lookup, not one scan (and a point
    lookup) per variation."""

    def _make_variation_with_content(self, delivery_day, dsd):
        variation = ShareTypeVariationFactory()
        share = ShareFactory(
            year=2025,
            delivery_week=10,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        ShareContentFactory(
            share=share,
            delivery_station=dsd.delivery_station,
            amount=Decimal("5"),
            unit="KG",
            size="M",
        )
        return variation.pk

    def test_scan_is_batched_across_variations(self, tenant):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        delivery_day = SharesDeliveryDayFactory(day_number=2)
        dsd = DeliveryStationDayFactory(delivery_day=delivery_day, tour_number=1)

        few_ids = [
            self._make_variation_with_content(delivery_day, dsd) for _ in range(2)
        ]
        with CaptureQueriesContext(connection) as ctx_small:
            calculate_historical_share_type_variation_averages(few_ids, 2026, 15)
        small = len(ctx_small.captured_queries)

        many_ids = few_ids + [
            self._make_variation_with_content(delivery_day, dsd) for _ in range(6)
        ]
        with CaptureQueriesContext(connection) as ctx_large:
            calculate_historical_share_type_variation_averages(many_ids, 2026, 15)
        large = len(ctx_large.captured_queries)

        assert large - small <= 2, (
            f"historical averages N+1 suspected: 2 variations -> {small} queries, "
            f"8 variations -> {large} queries (delta {large - small})."
        )
