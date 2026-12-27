"""Movement-recompute invariant: any path that cascade-removes theoretical
HARVEST/PURCHASE/WASH/CLEAN movements must re-cascade snapshots + re-derive
actual corrections, capturing BOTH the content movements AND the theoretical
half — else the stock projection is left permanently stale. Locks the service
delete (delete_share_planning), the Forecast-delete viewset, the
wipe-and-rebuild replace_share_planning, the ShareContent DELETE
endpoint, and the theoretical-object DELETE endpoints.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
import time_machine
from django.urls import reverse

from apps.commissioning.models import (
    MovementShareArticle,
    ShareContent,
)
from apps.commissioning.models.choices import MovementTypeOptions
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

_RECALC = (
    "apps.commissioning.services.theoretical_objects.recalculate_actual_corrections"
)
_CASCADE = (
    "apps.commissioning.services.snapshot_service.SnapshotService.cascade_for_movements"
)


def _build_harvest_share_content():
    """A ShareContent with a forecast + real demand → after recompute it owns a
    theoretical HARVEST movement (is_theoretical) that cascades on delete."""
    storage = StorageFactory(is_short_term_harvest_storage=True)
    sdd = SharesDeliveryDayFactory(day_number=2)
    stv = ShareTypeVariationFactory()
    share = ShareFactory(
        year=YEAR, delivery_week=WEEK, delivery_day=sdd, share_type_variation=stv
    )
    station = DeliveryStationFactory()
    dsd = DeliveryStationDayFactory(delivery_station=station, delivery_day=sdd)
    article = ShareArticleFactory()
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


def _captured_includes_theoretical_harvest(recalc_mock):
    captured = list(recalc_mock.call_args[0][0])
    return any(
        m.movement_type == MovementTypeOptions.HARVEST and m.is_theoretical
        for m in captured
    )


@pytest.mark.django_db
class TestDeletePathsRecompute:
    def test_delete_share_planning_recalcs_with_theoretical_movement(self, tenant):
        article, _forecast, _sc = _build_harvest_share_content()
        assert _has_theoretical_harvest_movement()  # precondition

        with patch(_RECALC) as recalc, patch(_CASCADE) as cascade:
            ShareContentService().delete_share_planning(
                slot=PlanningSlot(
                    year=YEAR,
                    delivery_week=WEEK,
                    share_article_id=str(article.id),
                    unit="KG",
                    size="M",
                ),
            )

        cascade.assert_called_once()
        recalc.assert_called_once()
        assert _captured_includes_theoretical_harvest(recalc), (
            "delete_share_planning must capture the cascaded theoretical HARVEST "
            "movement (not just the SHARECONTENT half) and re-derive corrections"
        )

    def test_delete_share_planning_defers_cascade_after_theoretical(self, tenant):
        # Lock-order guard: the theoretical_sum pass
        # (recalculate_actual_corrections) must run BEFORE the single
        # current_balance cascade (cascade_for_movements), and the cascade must
        # be DEFERRED (collect_movements passed) so it runs exactly once — else
        # delete_share_planning inverts the global theoretical_sum ->
        # current_balance order and can AB/BA-deadlock a concurrent count/recompute.
        from unittest.mock import Mock

        article, _forecast, _sc = _build_harvest_share_content()
        assert _has_theoretical_harvest_movement()

        manager = Mock()
        with patch(_RECALC, manager.recalc), patch(_CASCADE, manager.cascade):
            ShareContentService().delete_share_planning(
                slot=PlanningSlot(
                    year=YEAR,
                    delivery_week=WEEK,
                    share_article_id=str(article.id),
                    unit="KG",
                    size="M",
                ),
            )

        called = [c[0] for c in manager.mock_calls]
        assert "recalc" in called and "cascade" in called
        assert called.index("recalc") < called.index("cascade"), (
            "theoretical_sum pass must precede the current_balance cascade"
        )
        # Deferred into a single current_balance pass.
        assert manager.recalc.call_args.kwargs.get("collect_movements") is not None
        manager.cascade.assert_called_once()

    def test_forecast_delete_recalcs_with_theoretical_movement(
        self, api_client, tenant
    ):
        # On Monday of week 15 the forecast's week is the current one, which
        # the forecast endpoint does not refuse as read-only.
        with time_machine.travel(datetime.datetime(2026, 4, 6, 12, 0), tick=False):
            _article, forecast, sc = _build_harvest_share_content()
            assert _has_theoretical_harvest_movement()

            with patch(_RECALC) as recalc, patch(_CASCADE) as cascade:
                resp = api_client.delete(reverse("forecast-detail", args=[forecast.id]))

        assert resp.status_code in (200, 204), resp.content
        assert not ShareContent.objects.filter(id=sc.id).exists()  # cascaded away
        cascade.assert_called_once()
        recalc.assert_called_once()
        assert _captured_includes_theoretical_harvest(recalc)

    def test_replace_share_planning_nonempty_recalcs_with_theoretical_movement(
        self, tenant
    ):
        # The wipe-and-rebuild (non-empty) branch of replace_share_planning
        # must capture the theoretical half + re-derive corrections, like
        # delete_share_planning. The rebuild also recalcs internally, so our
        # capture-driven call is the LAST one (read via call_args).
        article, _forecast, sc = _build_harvest_share_content()
        assert _has_theoretical_harvest_movement()
        data = {
            "year": YEAR,
            "delivery_week": WEEK,
            f"day_{sc.share.delivery_day_id}_variation_"
            f"{sc.share.share_type_variation_id}": "3",
        }

        with patch(_RECALC) as recalc, patch(_CASCADE) as cascade:
            ShareContentService().replace_share_planning(
                slot=PlanningSlot(
                    year=YEAR,
                    delivery_week=WEEK,
                    share_article_id=str(article.id),
                    unit="KG",
                    size="M",
                ),
                data=data,
            )

        cascade.assert_called()
        recalc.assert_called()
        assert _captured_includes_theoretical_harvest(recalc), (
            "replace_share_planning (non-empty) must capture the cascaded "
            "theoretical HARVEST movement and re-derive corrections"
        )

    def test_replace_share_planning_empty_clear_recalcs_with_theoretical_movement(
        self, tenant
    ):
        # Empty-clear branch: clearing every cell rebuilds/drops rows and
        # cascades their theoretical movements; the dropped/cleared dimensions'
        # actual corrections must still be re-derived (not just snapshots).
        article, _forecast, _sc = _build_harvest_share_content()
        assert _has_theoretical_harvest_movement()
        # Empty payload (no day-variation cells) → the empty-clear branch.
        data = {"year": YEAR, "delivery_week": WEEK}

        with patch(_RECALC) as recalc, patch(_CASCADE) as cascade:
            ShareContentService().replace_share_planning(
                slot=PlanningSlot(
                    year=YEAR,
                    delivery_week=WEEK,
                    share_article_id=str(article.id),
                    unit="KG",
                    size="M",
                ),
                data=data,
            )

        cascade.assert_called()
        recalc.assert_called()
        assert _captured_includes_theoretical_harvest(recalc)

    def test_share_content_perform_destroy_recalcs_with_theoretical_movement(
        self, tenant
    ):
        # ShareContentViewSet.perform_destroy must capture both halves +
        # recalc. The endpoint's queryset is is_finalized-only, so the override is
        # exercised directly (route wiring verified separately via reverse()).
        from apps.commissioning.viewsets.share_planning_viewsets import (
            ShareContentViewSet,
        )

        _article, _forecast, sc = _build_harvest_share_content()
        assert _has_theoretical_harvest_movement()

        with patch(_RECALC) as recalc, patch(_CASCADE) as cascade:
            ShareContentViewSet().perform_destroy(sc)

        assert not ShareContent.objects.filter(id=sc.id).exists()
        cascade.assert_called()
        recalc.assert_called()
        assert _captured_includes_theoretical_harvest(recalc)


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
