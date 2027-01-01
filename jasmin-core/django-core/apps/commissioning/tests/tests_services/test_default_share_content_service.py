"""Tests for DefaultShareContentService."""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
import time_machine

from apps.commissioning.errors import DefaultShareContentNoRunningWeek
from apps.commissioning.models import (
    DefaultShareContent,
    MovementShareArticle,
    Share,
    ShareContent,
    ShareType,
    TheoreticalHarvest,
)
from apps.commissioning.services.default_share_content_service import (
    DefaultShareContentService,
)
from apps.commissioning.tests.factories import (
    DefaultShareContentFactory,
    DeliveryStationDayFactory,
    ForecastFactory,
    MemberFactory,
    MovementShareArticleFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)
from core.errors import JasminError


# ---------------------------------------------------------------------------
# _filter_weeks  (pure — no DB)
# ---------------------------------------------------------------------------
class TestFilterWeeks:
    def test_no_filters_returns_all(self):
        result = DefaultShareContentService._filter_weeks(range(1, 6))
        assert result == [1, 2, 3, 4, 5]

    def test_only_odd(self):
        result = DefaultShareContentService._filter_weeks(range(1, 7), only_odd=True)
        assert result == [1, 3, 5]

    def test_only_even(self):
        result = DefaultShareContentService._filter_weeks(range(1, 7), only_even=True)
        assert result == [2, 4, 6]

    def test_only_every_three(self):
        result = DefaultShareContentService._filter_weeks(
            range(1, 10), only_every_three=True
        )
        # indices 0, 3, 6 → weeks 1, 4, 7
        assert result == [1, 4, 7]

    def test_empty_range(self):
        result = DefaultShareContentService._filter_weeks(range(0, 0))
        assert result == []


# ---------------------------------------------------------------------------
# _detect_week_pattern  (pure — no DB)
# ---------------------------------------------------------------------------
class TestDetectWeekPattern:
    def test_all_weeks(self):
        (
            only_odd,
            only_even,
            every_three,
        ) = DefaultShareContentService._detect_week_pattern([1, 2, 3, 4], 1, 4)
        assert not only_odd
        assert not only_even
        assert not every_three

    def test_odd_weeks(self):
        (
            only_odd,
            only_even,
            every_three,
        ) = DefaultShareContentService._detect_week_pattern([1, 3, 5], 1, 6)
        assert only_odd
        assert not only_even

    def test_even_weeks(self):
        (
            only_odd,
            only_even,
            every_three,
        ) = DefaultShareContentService._detect_week_pattern([2, 4, 6], 1, 6)
        assert not only_odd
        assert only_even

    def test_reads_a_pattern_against_the_weeks_a_size_runs_in(self):
        # Odd weeks 1–15, with no size running in weeks 7–10.
        running = set(range(1, 7)) | set(range(11, 16))
        (
            only_odd,
            only_even,
            every_three,
        ) = DefaultShareContentService._detect_week_pattern(
            [1, 3, 5, 11, 13, 15], 1, 15, running
        )
        assert only_odd
        assert not only_even
        assert not every_three

    def test_keeps_the_pattern_of_rows_in_weeks_no_size_runs_in(self):
        # Odd weeks 1–15 stored for a size that runs only from week 7.
        running = set(range(7, 16))
        (
            only_odd,
            only_even,
            every_three,
        ) = DefaultShareContentService._detect_week_pattern(
            [1, 3, 5, 7, 9, 11, 13, 15], 1, 15, running
        )
        assert only_odd
        assert not only_even
        assert not every_three

    def test_every_three_weeks(self):
        # range_1=1, range_2=7 → expected indices 0,3,6 → weeks 1,4,7
        (
            only_odd,
            only_even,
            every_three,
        ) = DefaultShareContentService._detect_week_pattern([1, 4, 7], 1, 7)
        assert every_three

    # ``weeks`` holds one entry per size and week.
    @pytest.mark.parametrize("weeks", [[15], [16], [15, 15]])
    def test_a_single_week_shows_no_pattern(self, weeks):
        week = weeks[0]
        pattern = DefaultShareContentService._detect_week_pattern(weeks, week, week)
        assert pattern == (False, False, False)

    def test_two_weeks_show_a_pattern(self):
        pattern = DefaultShareContentService._detect_week_pattern([15, 18], 15, 18)
        assert pattern == (False, False, True)


# ---------------------------------------------------------------------------
# _get_future_weeks  (pure — no DB)
# ---------------------------------------------------------------------------
class TestGetFutureWeeks:
    def test_returns_only_future(self):
        # Use a date in the middle of a year
        current = datetime.date(2026, 6, 1)  # a Monday in week 23
        weeks = [20, 22, 24, 26]
        result = DefaultShareContentService._get_future_weeks(2026, weeks, current)
        # Week 20 Mon=May 11, Week 22 Mon=May 25, Week 24 Mon=Jun 8, Week 26 Mon=Jun 22
        # Only weeks whose Monday >= Jun 1 should pass
        assert all(date >= current for _, date in result)

    def test_empty_when_all_past(self):
        current = datetime.date(2026, 12, 31)
        result = DefaultShareContentService._get_future_weeks(2026, [1, 2, 3], current)
        assert result == []


# ---------------------------------------------------------------------------
# create_default_share_content
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCreateDefaultShareContent:
    def test_creates_records_for_week_range(self, tenant):
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()

        data = {
            "year": 2026,
            "share_article": str(article.pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 15,
            "range_2": 17,
            "unit": "KG",
            "size": "M",
            f"amount_{variation.pk}": "3.5",
        }

        result = DefaultShareContentService.create_default_share_content(data)
        assert len(result) == 3  # weeks 15, 16, 17

        db_count = DefaultShareContent.objects.filter(
            year=2026, share_article=article, unit="KG", size="M"
        ).count()
        assert db_count == 3

    def test_zero_amount_is_dropped_as_scaffold(self, tenant):
        # "0" is scaffold, not a real plan (same as HarvestSharePlanning): no
        # zero-quantity default row is persisted, but a sibling non-zero
        # variation still is.
        article = ShareArticleFactory()
        var_zero = ShareTypeVariationFactory(size="S")
        var_real = ShareTypeVariationFactory(size="M", share_type=var_zero.share_type)
        data = {
            "year": 2026,
            "share_article": str(article.pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 15,
            "range_2": 17,
            "unit": "KG",
            "size": "M",
            f"amount_{var_zero.pk}": "0",
            f"amount_{var_real.pk}": "4",
        }
        DefaultShareContentService.create_default_share_content(data)

        assert not DefaultShareContent.objects.filter(
            share_type_variation=var_zero
        ).exists()
        assert (
            DefaultShareContent.objects.filter(share_type_variation=var_real).count()
            == 3
        )

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_plans_a_size_only_for_the_weeks_it_runs(self, tenant):
        """A size replaced during the planned weeks gets plan rows, shares and
        contents up to its last week, and its successor from its first."""
        article = ShareArticleFactory()
        old = ShareTypeVariationFactory(
            size="M", valid_until=datetime.date(2026, 12, 27)
        )
        new = ShareTypeVariationFactory(
            size="M",
            share_type=old.share_type,
            valid_from=datetime.date(2026, 12, 28),
        )
        DeliveryStationDayFactory(delivery_day=SharesDeliveryDayFactory(day_number=2))
        data = {
            "year": 2026,
            "share_article": str(article.pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 50,
            "range_2": 53,
            "unit": "KG",
            "size": "M",
            f"amount_{old.pk}": "2",
            f"amount_{new.pk}": "3",
        }

        DefaultShareContentService.create_default_share_content(data)

        def plan_weeks(variation):
            return sorted(
                DefaultShareContent.objects.filter(
                    share_type_variation=variation
                ).values_list("delivery_week", flat=True)
            )

        def content_weeks(variation):
            return sorted(
                ShareContent.objects.filter(
                    share__share_type_variation=variation
                ).values_list("share__delivery_week", flat=True)
            )

        assert plan_weeks(old) == content_weeks(old) == [50, 51, 52]
        assert plan_weeks(new) == content_weeks(new) == [53]

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_plans_a_week_only_for_the_stations_served_that_week(self, tenant):
        """A station that stopped, one that starts later and an inactive one get
        contents only for the weeks they are served in."""
        day = SharesDeliveryDayFactory(day_number=2)
        running = DeliveryStationDayFactory(delivery_day=day)
        ended = DeliveryStationDayFactory(
            delivery_day=day, valid_until=datetime.date(2026, 5, 31)
        )
        starting = DeliveryStationDayFactory(
            delivery_day=day, valid_from=datetime.date(2026, 11, 16)
        )
        inactive = DeliveryStationDayFactory(
            delivery_day=day, delivery_station__is_active=False
        )
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()

        DefaultShareContentService.create_default_share_content(
            {
                "year": 2026,
                "share_article": str(article.pk),
                "share_option": "HARVEST_SHARE",
                "range_1": 46,
                "range_2": 47,
                "unit": "KG",
                "size": "M",
                f"amount_{variation.pk}": "2",
            }
        )

        def planned_weeks(station_day):
            return sorted(
                ShareContent.objects.filter(
                    share_article=article,
                    delivery_station=station_day.delivery_station,
                ).values_list("share__delivery_week", flat=True)
            )

        assert planned_weeks(running) == [46, 47]
        assert planned_weeks(starting) == [47]
        assert planned_weeks(ended) == []
        assert planned_weeks(inactive) == []

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_refuses_amounts_only_for_sizes_running_in_none_of_the_weeks(self, tenant):
        variation = ShareTypeVariationFactory(valid_from=datetime.date(2027, 1, 4))
        data = {
            "year": 2026,
            "share_article": str(ShareArticleFactory().pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 40,
            "range_2": 42,
            "unit": "KG",
            "size": "M",
            f"amount_{variation.pk}": "2",
        }

        with pytest.raises(DefaultShareContentNoRunningWeek):
            DefaultShareContentService.create_default_share_content(data)
        assert not DefaultShareContent.objects.filter(
            share_type_variation=variation
        ).exists()

    def test_raises_on_missing_amounts(self, tenant):
        article = ShareArticleFactory()
        data = {
            "year": 2026,
            "share_article": str(article.pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 15,
            "range_2": 17,
            "unit": "KG",
            "size": "M",
        }
        with pytest.raises(JasminError, match="No share type variation amounts"):
            DefaultShareContentService.create_default_share_content(data)

    def test_raises_on_missing_field(self, tenant):
        data = {"year": 2026, "amount_1": "5"}
        with pytest.raises(JasminError, match="Missing required field"):
            DefaultShareContentService.create_default_share_content(data)

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_creates_shares_for_future_weeks(self, tenant):
        """When delivery days and stations exist, Share + ShareContent rows are created."""
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=delivery_day)

        # Use a far-future year so all weeks are "future"
        data = {
            "year": 2030,
            "share_article": str(article.pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 10,
            "range_2": 10,
            "unit": "KG",
            "size": "M",
            f"amount_{variation.pk}": "2",
        }
        DefaultShareContentService.create_default_share_content(data)

        share = Share.objects.filter(year=2030, delivery_week=10).first()
        assert share is not None
        assert ShareContent.objects.filter(
            share__year=2030, share_article=article
        ).exists()

        # The bulk-create path bypasses ``Share.save()``, so it must default
        # ALL day fields (including ``get_current_stock_day``) from the delivery
        # day in memory — a NULL one would cost the share its theoretical
        # amounts.
        assert share.harvesting_day == delivery_day.default_harvesting_day
        assert share.packing_day == delivery_day.default_packing_day
        assert share.washing_day == delivery_day.default_washing_day
        assert share.cleaning_day == delivery_day.default_cleaning_day
        assert share.get_current_stock_day == delivery_day.default_get_current_stock_day

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_the_shares_contents_go_to_the_articles_own_packing_station(self, tenant):
        article = ShareArticleFactory(default_packing_station=3)
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=delivery_day)
        data = {
            "year": 2030,
            "share_article": str(article.pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 10,
            "range_2": 10,
            "unit": "KG",
            "size": "M",
            f"amount_{variation.pk}": "2",
        }

        DefaultShareContentService.create_default_share_content(data)

        contents = ShareContent.objects.filter(share__year=2030, share_article=article)
        assert contents.exists()
        assert {content.packing_station for content in contents} == {3}

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_the_shares_contents_keep_the_articles_bunch_weight(self, tenant):
        article = ShareArticleFactory(kg_per_bunch_S=Decimal("0.200"))
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=delivery_day)
        data = {
            "year": 2030,
            "share_article": str(article.pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 10,
            "range_2": 10,
            "unit": "BUNCH",
            "size": "S",
            f"amount_{variation.pk}": "2",
        }

        DefaultShareContentService.create_default_share_content(data)

        contents = ShareContent.objects.filter(share__year=2030, share_article=article)
        assert contents.exists()
        assert {content.kg_per_piece for content in contents} == {Decimal("0.200")}

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_the_shares_contents_link_the_weeks_forecast(self, tenant):
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=delivery_day)
        forecast = ForecastFactory(
            year=2030, delivery_week=10, share_article=article, unit="KG", size="M"
        )
        data = {
            "year": 2030,
            "share_article": str(article.pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 10,
            "range_2": 11,
            "unit": "KG",
            "size": "M",
            f"amount_{variation.pk}": "2",
        }

        DefaultShareContentService.create_default_share_content(data)

        contents = ShareContent.objects.filter(share__year=2030, share_article=article)
        assert {
            (content.share.delivery_week, content.forecast_id) for content in contents
        } == {(10, forecast.pk), (11, None)}
        assert TheoreticalHarvest.objects.filter(
            share_content__in=contents.filter(share__delivery_week=10)
        ).exists()

    @staticmethod
    def _slot_in_week_10():
        """An article, a size, a delivery station and the size's share there in
        week 10 of 2030."""
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        delivery_day = SharesDeliveryDayFactory(day_number=2)
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)
        share, _ = Share.get_or_create_for_delivery(
            year=2030,
            delivery_week=10,
            delivery_day=delivery_day,
            share_type_variation=variation,
        )
        return article, variation, station_day.delivery_station, share

    @staticmethod
    def _plan_weeks_10_and_11(article, variation, **fields):
        DefaultShareContentService.create_default_share_content(
            {
                "year": 2030,
                "share_article": str(article.pk),
                "share_option": "HARVEST_SHARE",
                "range_1": 10,
                "range_2": 11,
                "unit": "KG",
                "size": "M",
                f"amount_{variation.pk}": "0.4",
                **fields,
            }
        )

    @pytest.mark.parametrize("stored", [None, Decimal("0")])
    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_a_row_its_forecast_left_empty_takes_the_amount(self, tenant, stored):
        article, variation, station, share = self._slot_in_week_10()
        forecast = ForecastFactory(
            year=2030, delivery_week=10, share_article=article, unit="KG", size="M"
        )
        unfilled = ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station=station,
            amount=stored,
            forecast=forecast,
        )

        self._plan_weeks_10_and_11(article, variation)

        unfilled.refresh_from_db()
        assert unfilled.amount == Decimal("0.4")
        assert unfilled.forecast_id == forecast.pk
        assert unfilled.seller_id is None
        contents = ShareContent.objects.filter(share__year=2030, share_article=article)
        assert {
            (content.share.delivery_week, content.amount) for content in contents
        } == {(10, Decimal("0.4")), (11, Decimal("0.4"))}
        assert contents.get(share__delivery_week=10) == unfilled
        assert TheoreticalHarvest.objects.filter(share_content=unfilled).exists()

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_an_empty_row_without_a_forecast_gets_amount_and_seller(self, tenant):
        article, variation, station, share = self._slot_in_week_10()
        unfilled = ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station=station,
            amount=Decimal("0"),
        )
        seller = ResellerFactory()

        self._plan_weeks_10_and_11(article, variation, seller=str(seller.pk))

        unfilled.refresh_from_db()
        assert unfilled.amount == Decimal("0.4")
        assert unfilled.forecast_id is None
        assert unfilled.seller_id == seller.pk

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_a_row_with_an_amount_stays_as_planned(self, tenant):
        article, variation, station, share = self._slot_in_week_10()
        forecast = ForecastFactory(
            year=2030, delivery_week=10, share_article=article, unit="KG", size="M"
        )
        planned = ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station=station,
            amount=Decimal("1.5"),
            forecast=forecast,
        )

        self._plan_weeks_10_and_11(article, variation)

        planned.refresh_from_db()
        assert planned.amount == Decimal("1.5")
        assert planned.forecast_id == forecast.pk


# ---------------------------------------------------------------------------
# get_default_share_content_list  (needed-amount query-count lock)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestGetDefaultShareContentListQueryCount:
    """The bulk list computes a per-group "needed amount" from active
    subscriptions. Subscriber counts are precomputed ONCE for the page, so the
    query count must not grow with the number of (article/unit/size) groups —
    no per-group, per-variation subscription aggregation."""

    @staticmethod
    def _seed_group(article, variation):
        DefaultShareContentFactory(
            year=2026,
            share_article=article,
            share_type_variation=variation,
            delivery_week=10,
            unit="KG",
            size="M",
            amount=Decimal("2"),
        )

    def test_needed_amount_is_scale_invariant_in_group_count(self, tenant):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        # One active subscription on the shared variation so the needed-amount
        # math actually exercises the subscriber count (non-vacuity).
        variation = ShareTypeVariationFactory()
        SubscriptionFactory(
            member=MemberFactory(),
            share_type_variation=variation,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2027, 1, 3),  # Sunday, ~1 year later
            quantity=1,
        )

        for _ in range(2):
            self._seed_group(ShareArticleFactory(), variation)
        with CaptureQueriesContext(connection) as small_ctx:
            small = DefaultShareContentService.get_default_share_content_list(2026)

        for _ in range(6):
            self._seed_group(ShareArticleFactory(), variation)
        with CaptureQueriesContext(connection) as large_ctx:
            large = DefaultShareContentService.get_default_share_content_list(2026)

        # Non-vacuity: groups present and the subscriber-driven needed amount
        # was actually computed (> 0 means the subscription was counted).
        assert len(small) == 2
        assert len(large) == 8
        assert any(Decimal(row["needed_amount"]) > 0 for row in large)

        # The N+1 lock: 4× more groups must NOT add proportional queries.
        delta = len(large_ctx.captured_queries) - len(small_ctx.captured_queries)
        assert delta <= 3, (
            f"needed-amount N+1 suspected: 2 groups -> "
            f"{len(small_ctx.captured_queries)} queries, 8 groups -> "
            f"{len(large_ctx.captured_queries)} queries (delta {delta})."
        )


# ---------------------------------------------------------------------------
# update_default_share_content  (snapshot cascade + recompute on trim)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestUpdateDefaultShareContentCascades:
    """Trimming a default-content range deletes future-week ShareContent
    whose MovementShareArticle rows cascade away (FK on_delete=CASCADE). The
    service must cascade stock snapshots for those movements and recompute the
    affected shares — otherwise StockSnapshots / INVENTORY balances go stale
    and an emptied share (no replacement after the trim) is never rebuilt."""

    @patch(
        "apps.commissioning.services.snapshot_service.SnapshotService.cascade_for_movements",
        return_value=0,
    )
    @patch(
        "apps.commissioning.services.recompute.recompute_shares",
        return_value=None,
    )
    def test_deleting_future_share_content_cascades_snapshots_and_recomputes(
        self, mock_recompute, mock_cascade, tenant
    ):
        # Monday of week 8, so week 10 of 2030 stays a future week the update
        # replaces.
        with time_machine.travel(datetime.datetime(2030, 2, 18, 12, 0), tick=False):
            article = ShareArticleFactory()
            variation = ShareTypeVariationFactory()
            delivery_day = SharesDeliveryDayFactory(day_number=2)
            DeliveryStationDayFactory(delivery_day=delivery_day)

            # The slot's week is two weeks ahead, so the update deletes it.
            share = ShareFactory(
                year=2030,
                delivery_week=10,
                delivery_day=delivery_day,
                share_type_variation=variation,
            )
            share_content = ShareContentFactory(
                share=share,
                share_article=article,
                unit="KG",
                size="M",
                amount=Decimal("5"),
            )
            # A real movement on the slot — this is what the ShareContent .delete()
            # cascades away and what must drive the snapshot cascade afterwards.
            movement = MovementShareArticleFactory(
                share_content=share_content,
                share_article=article,
                unit="KG",
                size="M",
                movement_type="SHARECONTENT",
            )

            DefaultShareContentService.update_default_share_content(
                year=2030,
                share_article_id=str(article.pk),
                validated_data={
                    "year": 2030,
                    "share_article": str(article.pk),
                    "share_option": "HARVEST_SHARE",
                    "range_1": 10,
                    "range_2": 10,
                    "unit": "KG",
                    "size": "M",
                    f"amount_{variation.pk}": "2",
                },
            )

            # The old slot ShareContent and its movement were removed.
            assert not ShareContent.objects.filter(pk=share_content.pk).exists()
            assert not MovementShareArticle.objects.filter(pk=movement.pk).exists()

            # Snapshots were cascaded for the removed movement — otherwise
            # downstream balances go stale.
            mock_cascade.assert_called_once()
            cascaded_movements = mock_cascade.call_args.args[0]
            assert any(moved.pk == movement.pk for moved in cascaded_movements)

            # The emptied share was fed into recompute_shares so a share that loses
            # content with no replacement is rebuilt.
            recomputed_id_sets = [
                set(call.args[0]) for call in mock_recompute.call_args_list
            ]
            assert any(share.pk in ids for ids in recomputed_id_sets)

    def test_a_shortened_range_clears_the_weeks_it_drops(self, tenant):
        """A week the stored range covers and the new one leaves out loses its
        plan row and its contents, but for this week and the next, which a
        deleted plan row spares too. The suite's clock is in week 15."""
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        DeliveryStationDayFactory(delivery_day=SharesDeliveryDayFactory(day_number=2))
        data = {
            "year": 2026,
            "share_article": str(article.pk),
            "share_option": "HARVEST_SHARE",
            "range_1": 16,
            "range_2": 24,
            "unit": "KG",
            "size": "M",
            f"amount_{variation.pk}": "2",
        }
        DefaultShareContentService.create_default_share_content(data)

        DefaultShareContentService.update_default_share_content(
            year=2026,
            share_article_id=str(article.pk),
            validated_data={**data, "range_1": 19, "range_2": 21},
        )

        plan_weeks = sorted(
            DefaultShareContent.objects.filter(share_article=article).values_list(
                "delivery_week", flat=True
            )
        )
        content_weeks = sorted(
            set(
                ShareContent.objects.filter(share_article=article).values_list(
                    "share__delivery_week", flat=True
                )
            )
        )
        assert plan_weeks == [19, 20, 21]
        assert content_weeks == [16, 19, 20, 21]


@pytest.mark.django_db
class TestUpdateStartsTheWeekAfterNext:
    """A changed plan row plans its weeks anew from the week after next on. This
    week and the next stay as they are where the row covered them, and are
    filled like a new row's where it didn't. The suite's clock is on the Monday
    of week 15."""

    @pytest.fixture
    def setup(self, tenant):
        day = SharesDeliveryDayFactory(day_number=2)
        return {
            "article": ShareArticleFactory(),
            "variation": ShareTypeVariationFactory(),
            "stations": [
                DeliveryStationDayFactory(delivery_day=day).delivery_station
                for _ in range(3)
            ],
        }

    @staticmethod
    def _payload(setup, weeks, amount, year=2026, **fields):
        return {
            "year": year,
            "share_article": str(setup["article"].pk),
            "share_option": "HARVEST_SHARE",
            "range_1": weeks[0],
            "range_2": weeks[1],
            "unit": "KG",
            "size": "M",
            f"amount_{setup['variation'].pk}": amount,
            **fields,
        }

    def _create(self, setup, *args, **kwargs):
        DefaultShareContentService.create_default_share_content(
            self._payload(setup, *args, **kwargs)
        )

    def _update(self, setup, *args, year=2026, **kwargs):
        DefaultShareContentService.update_default_share_content(
            year,
            str(setup["article"].pk),
            self._payload(setup, *args, year=year, **kwargs),
        )

    @staticmethod
    def _contents(setup, week, station=None):
        contents = ShareContent.objects.filter(
            share_article=setup["article"], share__delivery_week=week
        )
        return contents.filter(delivery_station=station) if station else contents

    def _amounts(self, setup, week):
        """The week's amount per station, in the stations' order; ``None`` where
        a station has no row."""
        by_station = dict(
            self._contents(setup, week).values_list("delivery_station_id", "amount")
        )
        return [by_station.get(station.pk) for station in setup["stations"]]

    @pytest.mark.parametrize("day_of_change", [6, 9, 12])
    def test_keeps_this_and_next_week_as_adjusted_by_hand(self, setup, day_of_change):
        """On the Monday, the Thursday and the Sunday of week 15 alike."""
        self._create(setup, (15, 18), "0.5")
        adjusted, emptied, removed = setup["stations"]
        for week in (15, 16):
            self._contents(setup, week, adjusted).update(
                amount=Decimal("0.6"), is_finalized=True
            )
            self._contents(setup, week, emptied).update(amount=Decimal("0"))
            self._contents(setup, week, removed).delete()
        kept_ids = set(
            ShareContent.objects.filter(
                share_article=setup["article"], share__delivery_week__in=(15, 16)
            ).values_list("pk", flat=True)
        )

        with time_machine.travel(
            datetime.datetime(2026, 4, day_of_change, 12, 0), tick=False
        ):
            self._update(setup, (15, 18), "0.55")

        for week in (15, 16):
            assert self._amounts(setup, week) == [Decimal("0.6"), Decimal("0"), None]
            assert self._contents(setup, week, adjusted).get().is_finalized
        assert kept_ids == set(
            ShareContent.objects.filter(
                share_article=setup["article"], share__delivery_week__in=(15, 16)
            ).values_list("pk", flat=True)
        )
        for week in (17, 18):
            assert self._amounts(setup, week) == [Decimal("0.55")] * 3
        assert set(
            DefaultShareContent.objects.filter(
                share_article=setup["article"]
            ).values_list("delivery_week", "amount")
        ) == {(week, Decimal("0.55")) for week in (15, 16, 17, 18)}

    def test_plans_a_later_week_anew_also_where_adjusted_by_hand(self, setup):
        self._create(setup, (15, 18), "0.5")
        self._contents(setup, 17, setup["stations"][0]).update(amount=Decimal("0.6"))

        self._update(setup, (15, 18), "0.55")

        assert self._amounts(setup, 17) == [Decimal("0.55")] * 3

    def test_an_earlier_start_fills_this_and_next_week(self, setup):
        """Like a new row, it leaves an amount already planned there."""
        self._create(setup, (18, 19), "0.5")
        self._create(setup, (16, 16), "0.8")
        DefaultShareContent.objects.filter(
            share_article=setup["article"], delivery_week=16
        ).delete()
        self._contents(setup, 16, setup["stations"][1]).update(amount=None)
        self._contents(setup, 16, setup["stations"][2]).delete()

        self._update(setup, (15, 19), "0.55")

        assert self._amounts(setup, 16) == [
            Decimal("0.8"),
            Decimal("0.55"),
            Decimal("0.55"),
        ]
        for week in (15, 17, 18, 19):
            assert self._amounts(setup, week) == [Decimal("0.55")] * 3

    def test_another_week_pattern_fills_only_the_weeks_it_newly_covers(self, setup):
        self._create(setup, (15, 20), "0.5", only_odd_weeks=True)

        self._update(setup, (15, 20), "0.55", only_even_weeks=True)

        assert self._amounts(setup, 15) == [Decimal("0.5")] * 3
        for week in (16, 18, 20):
            assert self._amounts(setup, week) == [Decimal("0.55")] * 3
        for week in (17, 19):
            assert self._amounts(setup, week) == [None] * 3

    @pytest.mark.parametrize(
        ("weekly_planning", "day_of_change", "first_changed_week"),
        [(True, 9, 17), (False, 9, 16), (False, 6, 15), (False, 12, 16)],
    )
    def test_without_weekly_planning_a_change_starts_next_week(
        self, setup, weekly_planning, day_of_change, first_changed_week
    ):
        """Such an option has no page to correct a single week on. On the
        Monday, the running week counts as well, as for a new row."""
        setup["variation"] = ShareTypeVariationFactory(
            share_type=ShareTypeFactory(
                share_option="HONEY_SHARE", needs_complex_planning=weekly_planning
            )
        )
        self._create(setup, (15, 18), "0.5", share_option="HONEY_SHARE")

        with time_machine.travel(
            datetime.datetime(2026, 4, day_of_change, 12, 0), tick=False
        ):
            DefaultShareContentService.update_default_share_content(
                2026,
                str(setup["article"].pk),
                self._payload(setup, (15, 18), "0.55", share_option="HONEY_SHARE"),
                share_option="HONEY_SHARE",
            )

        for week in (15, 16, 17, 18):
            amount = "0.55" if week >= first_changed_week else "0.5"
            assert self._amounts(setup, week) == [Decimal(amount)] * 3

    @pytest.mark.parametrize(
        ("weekly_planning", "day_of_delete", "first_cleared_week"),
        [(True, 9, 17), (False, 9, 16), (False, 6, 15), (False, 12, 16)],
    )
    def test_a_delete_clears_from_the_week_a_change_starts(
        self, setup, weekly_planning, day_of_delete, first_cleared_week
    ):
        setup["variation"] = ShareTypeVariationFactory(
            share_type=ShareTypeFactory(
                share_option="HONEY_SHARE", needs_complex_planning=weekly_planning
            )
        )
        self._create(setup, (15, 18), "0.5", share_option="HONEY_SHARE")

        with time_machine.travel(
            datetime.datetime(2026, 4, day_of_delete, 12, 0), tick=False
        ):
            DefaultShareContentService.delete_default_share_content(
                2026, setup["article"], "KG", "M", share_option="HONEY_SHARE"
            )

        for week in (15, 16, 17, 18):
            amount = None if week >= first_cleared_week else Decimal("0.5")
            assert self._amounts(setup, week) == [amount] * 3

    @pytest.mark.parametrize(
        "other_type",
        [
            {
                "valid_from": datetime.date(2025, 1, 6),
                "valid_until": datetime.date(2026, 1, 4),
            },
            {"valid_from": datetime.date(2026, 12, 28)},
        ],
        ids=["ended", "upcoming"],
    )
    def test_only_the_running_share_type_decides(self, setup, other_type):
        """One with weekly planning before or after it doesn't count."""
        until = datetime.date(2026, 12, 27)
        running = ShareTypeFactory(
            share_option="HONEY_SHARE", needs_complex_planning=False, valid_until=until
        )
        setup["variation"] = ShareTypeVariationFactory(
            share_type=running, valid_until=until
        )
        ShareType.objects.create(
            name="Honey with weekly planning",
            share_option="HONEY_SHARE",
            needs_complex_planning=True,
            delivery_cycle="WEEKLY",
            **other_type,
        )
        self._create(setup, (15, 18), "0.5", share_option="HONEY_SHARE")

        with time_machine.travel(datetime.datetime(2026, 4, 9, 12, 0), tick=False):
            DefaultShareContentService.update_default_share_content(
                2026,
                str(setup["article"].pk),
                self._payload(setup, (15, 18), "0.55", share_option="HONEY_SHARE"),
                share_option="HONEY_SHARE",
            )

        assert self._amounts(setup, 15) == [Decimal("0.5")] * 3
        for week in (16, 17, 18):
            assert self._amounts(setup, week) == [Decimal("0.55")] * 3

    @time_machine.travel(datetime.datetime(2026, 12, 30, 12, 0), tick=False)
    def test_keeps_next_week_in_the_next_year(self, setup):
        """In week 53 of 2026, next week is week 1 of 2027."""
        self._create(setup, (1, 3), "0.5", year=2027)

        self._update(setup, (1, 3), "0.55", year=2027)

        assert self._amounts(setup, 1) == [Decimal("0.5")] * 3
        for week in (2, 3):
            assert self._amounts(setup, week) == [Decimal("0.55")] * 3


# ---------------------------------------------------------------------------
# get_default_share_content
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestGetDefaultShareContent:
    def test_returns_grouped_data(self, tenant):
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        DefaultShareContentFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            share_type_variation=variation,
            amount=Decimal("3"),
            unit="KG",
            size="M",
        )
        DefaultShareContentFactory(
            year=2026,
            delivery_week=16,
            share_article=article,
            share_type_variation=variation,
            amount=Decimal("3"),
            unit="KG",
            size="M",
        )

        result = DefaultShareContentService.get_default_share_content(
            2026, article.pk, "KG", "M"
        )
        assert result is not None
        assert result["range_1"] == 15
        assert result["range_2"] == 16
        assert f"amount_{variation.pk}" in result

    def test_returns_none_when_empty(self, tenant):
        article = ShareArticleFactory()
        result = DefaultShareContentService.get_default_share_content(
            2026, article.pk, "KG", "M"
        )
        assert result is None

    def test_raises_for_nonexistent_article(self, tenant):
        with pytest.raises(JasminError, match="does not exist"):
            DefaultShareContentService.get_default_share_content(
                2026, 999999, "KG", "M"
            )


# ---------------------------------------------------------------------------
# get_default_share_content_list
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestGetDefaultShareContentList:
    def test_returns_list_of_groups(self, tenant):
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        DefaultShareContentFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            share_type_variation=variation,
            unit="KG",
            size="M",
        )

        results = DefaultShareContentService.get_default_share_content_list(year=2026)
        assert len(results) == 1


# ---------------------------------------------------------------------------
# needed_amount of the long-term list
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestNeededAmount:
    """needed_amount = Σ over a slot's plan rows (one week of one size each) of
    amount × the size's subscribers, counted once at today's date."""

    @staticmethod
    def _plan(variation, weeks, amount, article):
        for week in weeks:
            DefaultShareContentFactory(
                year=2026,
                delivery_week=week,
                share_type_variation=variation,
                share_article=article,
                amount=Decimal(amount),
            )

    @staticmethod
    def _needed(article) -> Decimal:
        [row] = [
            row
            for row in DefaultShareContentService.get_default_share_content_list(2026)
            if row["share_article"] == article.id
        ]
        return Decimal(row["needed_amount"])

    @time_machine.travel(datetime.datetime(2026, 6, 1, 12, 0), tick=False)
    def test_multiplies_subscribers_amount_and_planned_weeks(self, tenant):
        variation = ShareTypeVariationFactory()
        station_day = DeliveryStationDayFactory()
        for _ in range(3):
            SubscriptionFactory(
                share_type_variation=variation,
                default_delivery_station_day=station_day,
            )
        article = ShareArticleFactory()
        self._plan(variation, (10, 11, 12), "2", article)

        # 3 subscribers × 2 KG × 3 weeks
        assert self._needed(article) == Decimal("18.00")

    @time_machine.travel(datetime.datetime(2026, 6, 1, 12, 0), tick=False)
    def test_counts_next_future_cohort_when_none_active_today(self, tenant):
        variation = ShareTypeVariationFactory()
        station_day = DeliveryStationDayFactory()
        for _ in range(2):
            SubscriptionFactory(
                share_type_variation=variation,
                default_delivery_station_day=station_day,
                valid_from=datetime.date(2026, 8, 3),
                valid_until=datetime.date(2026, 12, 27),
            )
        article = ShareArticleFactory()
        self._plan(variation, (10, 11, 12), "2", article)

        # 2 subscribers starting later × 2 × 3 weeks
        assert self._needed(article) == Decimal("12.00")

    @time_machine.travel(datetime.datetime(2026, 6, 1, 12, 0), tick=False)
    def test_counts_each_size_for_the_weeks_it_runs(self, tenant):
        small = ShareTypeVariationFactory(size="S")
        medium = ShareTypeVariationFactory(size="M", share_type=small.share_type)
        station_day = DeliveryStationDayFactory()
        for variation in (small, small, medium):
            SubscriptionFactory(
                share_type_variation=variation,
                default_delivery_station_day=station_day,
            )
        article = ShareArticleFactory()
        self._plan(small, (10, 11, 12), "1", article)
        self._plan(medium, (12,), "2", article)

        # S: 2 subscribers × 1 × 3 weeks; M: 1 subscriber × 2 × 1 week
        assert self._needed(article) == Decimal("8.00")


# ---------------------------------------------------------------------------
# delete_default_share_content
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDeleteDefaultShareContent:
    def test_deletes_every_week_of_the_slot(self, tenant):
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        DefaultShareContentFactory(
            year=2026,
            share_article=article,
            share_type_variation=variation,
            unit="KG",
            size="M",
        )
        DefaultShareContentFactory(
            year=2026,
            share_article=article,
            share_type_variation=variation,
            unit="KG",
            size="M",
            delivery_week=16,
        )

        count = DefaultShareContentService.delete_default_share_content(
            2026, article, "KG", "M", share_option=None
        )
        assert count == 2
        assert not DefaultShareContent.objects.filter(year=2026).exists()

    def test_leaves_the_articles_other_sizes_and_units_planned(self, tenant):
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()
        # Week 17 is among the weeks a delete clears.
        share = ShareFactory(
            year=2026, delivery_week=17, share_type_variation=variation
        )
        slots = [("KG", "M"), ("KG", "L"), ("PCS", "M")]
        for unit, size in slots:
            plan = {"share_article": article, "unit": unit, "size": size}
            DefaultShareContentFactory(
                year=2026, delivery_week=17, share_type_variation=variation, **plan
            )
            ShareContentFactory(share=share, **plan)

        count = DefaultShareContentService.delete_default_share_content(
            2026, article, "KG", "M", share_option=None
        )

        assert count == 1
        for model in (DefaultShareContent, ShareContent):
            left = model.objects.filter(share_article=article)
            assert set(left.values_list("unit", "size")) == set(slots[1:])

    def test_returns_zero_for_no_match(self, tenant):
        count = DefaultShareContentService.delete_default_share_content(
            9999, ShareArticleFactory(), "KG", "M", share_option=None
        )
        assert count == 0
