"""Deleting, clearing or re-planning a planned share content takes its planned
harvest or purchase and its packed amount out of the stock. What was really
harvested or bought stays: the actual correction, netted against the plan while
there was one, counts in full once the plan is gone, and the stored balance
agrees with the movement ledger.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
import time_machine
from django.urls import reverse

from apps.commissioning.models import (
    CurrentStockBalance,
    Harvest,
    MovementShareArticle,
    Purchase,
    ShareContent,
)
from apps.commissioning.models.choices import MovementTypeOptions
from apps.commissioning.services.current_balance_service import CurrentBalanceService
from apps.commissioning.services.documentation_service import (
    GenericDocumentationService,
)
from apps.commissioning.services.order_content_service import OrderContentService
from apps.commissioning.services.planning_slots import PlanningSlot
from apps.commissioning.services.recompute import recompute_shares
from apps.commissioning.services.share_content_service import ShareContentService
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ForecastFactory,
    MemberFactory,
    OfferFactory,
    PaymentCycleFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
    StorageFactory,
    SubscriptionFactory,
)

YEAR, WEEK = 2026, 15

pytestmark = pytest.mark.usefixtures("clock_before_the_planned_weeks")


def _build_harvest_share_content(*, purchased=False):
    """A ShareContent with a forecast + real demand → after recompute it owns a
    theoretical HARVEST movement (is_theoretical) that cascades on delete. A
    ``purchased`` article has no forecast, and a PURCHASE movement instead."""
    storage = StorageFactory(is_short_term_harvest_storage=True)
    sdd = SharesDeliveryDayFactory(day_number=2)
    stv = ShareTypeVariationFactory()
    share = ShareFactory(
        year=YEAR, delivery_week=WEEK, delivery_day=sdd, share_type_variation=stv
    )
    station = DeliveryStationFactory()
    dsd = DeliveryStationDayFactory(delivery_station=station, delivery_day=sdd)
    article = ShareArticleFactory(is_purchased=purchased)
    forecast = None
    if not purchased:
        forecast = ForecastFactory(
            share_article=article,
            year=YEAR,
            delivery_week=WEEK,
            size="M",
            storage=storage,
        )
    sc = ShareContent.objects.create(
        share=share,
        share_article=article,
        delivery_station=station,
        amount=Decimal("5"),
        unit="KG",
        size="M",
        forecast=forecast,
    )
    member = MemberFactory()
    subscription = SubscriptionFactory(
        member=member,
        share_type_variation=stv,
        payment_cycle=PaymentCycleFactory(),
        default_delivery_station_day=dsd,
        quantity=1,
    )
    delivery = ShareDeliveryFactory(
        share=share, delivery_station_day=dsd, joker_taken=False
    )
    delivery.subscription = subscription
    delivery.save()

    recompute_shares([share.id])
    return article, forecast, sc


def _has_theoretical_harvest_movement():
    return MovementShareArticle.objects.filter(
        movement_type=MovementTypeOptions.HARVEST, is_theoretical=True
    ).exists()


def _assert_stock(article, amount):
    """The article's stored balance, and that the ledger agrees with it. Only
    this article's drift counts: transactional tests leave rows behind."""
    stored = CurrentStockBalance.objects.get(share_article=article)
    assert stored.balance == Decimal(amount)
    drift = CurrentBalanceService.get_drift()
    assert [row for row in drift if row["entity"][0] == str(article.id)] == []


def _document_eight(model, article):
    """Document 8 on the placeholder the planner wrote for the 5 it planned:
    5 planned + 3 correction - 5 packed leave 3."""
    GenericDocumentationService.update_with_related_objects(
        model.objects.get(share_article=article), {"amount": Decimal("8")}
    )
    _assert_stock(article, "3")


def _slot(article):
    return PlanningSlot(
        year=YEAR,
        delivery_week=WEEK,
        share_article_id=str(article.id),
        unit="KG",
        size="M",
    )


@pytest.mark.django_db
class TestDeletePathsRecompute:
    def test_deleting_the_planning_leaves_the_real_harvest(self, tenant):
        article, _forecast, _sc = _build_harvest_share_content()
        _document_eight(Harvest, article)

        ShareContentService().delete_share_planning(slot=_slot(article))

        _assert_stock(article, "8")

    def test_deleting_the_forecast_leaves_the_real_harvest(self, api_client, tenant):
        # On Monday of week 15 the forecast's week is the current one, which
        # the forecast endpoint does not refuse as read-only.
        with time_machine.travel(datetime.datetime(2026, 4, 6, 12, 0), tick=False):
            article, forecast, sc = _build_harvest_share_content()
            _document_eight(Harvest, article)

            resp = api_client.delete(reverse("forecast-detail", args=[forecast.id]))

        assert resp.status_code in (200, 204), resp.content
        assert not ShareContent.objects.filter(id=sc.id).exists()  # cascaded away
        _assert_stock(article, "8")

    def test_replanning_nets_the_real_harvest_against_the_new_plan(self, tenant):
        """3 planned + 5 correction - 3 packed."""
        article, _forecast, sc = _build_harvest_share_content()
        _document_eight(Harvest, article)
        cell = (
            f"day_{sc.share.delivery_day_id}"
            f"_variation_{sc.share.share_type_variation_id}"
        )

        ShareContentService().replace_share_planning(
            slot=_slot(article), data={cell: "3"}
        )

        _assert_stock(article, "5")

    def test_replanning_onto_another_day_leaves_the_real_harvest(self, tenant):
        """The new day has no subscriber, so nothing is planned for it, and the
        harvest stays on the day the plan left."""
        article, _forecast, sc = _build_harvest_share_content()
        _document_eight(Harvest, article)
        other_day = SharesDeliveryDayFactory(day_number=4, default_harvesting_day=3)
        DeliveryStationDayFactory(
            delivery_station=sc.delivery_station, delivery_day=other_day
        )
        cell = f"day_{other_day.id}_variation_{sc.share.share_type_variation_id}"

        ShareContentService().replace_share_planning(
            slot=_slot(article), data={cell: "3"}
        )

        planned = ShareContent.objects.get(share_article=article)
        assert planned.share.delivery_day_id == other_day.id
        _assert_stock(article, "8")

    def test_clearing_a_forecast_row_leaves_the_real_harvest(self, tenant):
        article, _forecast, sc = _build_harvest_share_content()
        _document_eight(Harvest, article)

        ShareContentService().replace_share_planning(slot=_slot(article), data={})

        sc.refresh_from_db()
        assert sc.amount is None
        _assert_stock(article, "8")

    def test_clearing_a_row_without_forecast_leaves_the_real_purchase(self, tenant):
        article, _forecast, sc = _build_harvest_share_content(purchased=True)
        _document_eight(Purchase, article)

        ShareContentService().replace_share_planning(slot=_slot(article), data={})

        assert not ShareContent.objects.filter(id=sc.id).exists()
        _assert_stock(article, "8")

    def test_deleting_a_share_content_leaves_the_real_harvest(self, tenant):
        # The endpoint serves only finalized contents, so the delete is called
        # directly.
        from apps.commissioning.viewsets.share_planning_viewsets import (
            ShareContentViewSet,
        )

        article, _forecast, sc = _build_harvest_share_content()
        _document_eight(Harvest, article)

        ShareContentViewSet().perform_destroy(sc)

        assert not ShareContent.objects.filter(share_article=article).exists()
        _assert_stock(article, "8")


def _stock_lock_kinds(delete) -> list[str]:
    """The kinds of the stock locks ``delete`` takes, in order."""
    with patch("core.db_locks.acquire_advisory_xact_lock") as lock:
        delete()
    kinds = [call.args[0].split(":")[0] for call in lock.call_args_list]
    return [kind for kind in kinds if kind in ("theoretical_sum", "current_balance")]


@pytest.mark.django_db
class TestDeletePathsLockOrder:
    """Every path takes all its ``theoretical_sum`` locks before the first
    ``current_balance`` one, so a delete can't deadlock with a save."""

    def _assert_in_order(self, kinds):
        assert set(kinds) == {"theoretical_sum", "current_balance"}
        assert kinds == sorted(kinds, reverse=True)

    def test_deleting_an_order_line(self, tenant):
        storage = StorageFactory(is_short_term_harvest_storage=True)
        article = ShareArticleFactory()
        ForecastFactory(
            share_article=article,
            year=YEAR,
            delivery_week=WEEK,
            size="M",
            storage=storage,
        )
        line = OrderContentService.create_order_with_content_and_crates(
            reseller=ResellerFactory(),
            year=YEAR,
            delivery_week=WEEK,
            day_number=2,
            offer=OfferFactory(share_article=article, amount=Decimal("100")),
            amount=Decimal("10"),
        )
        assert _has_theoretical_harvest_movement()

        self._assert_in_order(
            _stock_lock_kinds(
                lambda: OrderContentService.delete_order_content(line["id"])
            )
        )

    def test_deleting_the_planning(self, tenant):
        article, _forecast, _sc = _build_harvest_share_content()

        self._assert_in_order(
            _stock_lock_kinds(
                lambda: ShareContentService().delete_share_planning(slot=_slot(article))
            )
        )

    def test_deleting_a_forecast(self, api_client, tenant):
        with time_machine.travel(datetime.datetime(2026, 4, 6, 12, 0), tick=False):
            _article, forecast, _sc = _build_harvest_share_content()

            self._assert_in_order(
                _stock_lock_kinds(
                    lambda: api_client.delete(
                        reverse("forecast-detail", args=[forecast.id])
                    )
                )
            )

    def test_deleting_a_share_content(self, tenant):
        from apps.commissioning.viewsets.share_planning_viewsets import (
            ShareContentViewSet,
        )

        _article, _forecast, sc = _build_harvest_share_content()

        self._assert_in_order(
            _stock_lock_kinds(lambda: ShareContentViewSet().perform_destroy(sc))
        )
