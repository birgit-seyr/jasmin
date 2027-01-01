"""Tests for OfferService."""

from __future__ import annotations

from decimal import Decimal
from unittest import mock

import pytest
from django.utils import timezone

from apps.commissioning.models import (
    ForecastOfferGroup,
    Offer,
    ShareArticle,
    VirtualVariationComponent,
)
from apps.commissioning.services.offer_service import OfferService, offer_period
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    ForecastFactory,
    JasminUserFactory,
    OfferFactory,
    OfferGroupFactory,
    OfferPdfFactory,
    OrderContentFactory,
    OrderFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareArticleNetPriceFactory,
    ShareContentFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)


# ---------------------------------------------------------------------------
# annotate_offers_with_ordered_amounts
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestAnnotateOffersWithOrderedAmounts:
    def test_zero_when_no_orders(self, tenant):
        offer = OfferFactory(amount=Decimal("50"))
        qs = OfferService.annotate_offers_with_ordered_amounts(
            Offer.objects.filter(pk=offer.pk)
        )
        assert qs.first().amount_ordered == Decimal("0")

    def test_sums_matching_order_contents(self, tenant):
        article = ShareArticleFactory()
        offer = OfferFactory(share_article=article, amount=Decimal("50"))
        reseller = ResellerFactory()
        order_a = OrderFactory(
            reseller=reseller, year=2026, delivery_week=15, day_number=2
        )
        order_b = OrderFactory(
            reseller=reseller, year=2026, delivery_week=15, day_number=3
        )
        OrderContentFactory(
            order=order_a, offer=offer, share_article=None, amount=Decimal("10")
        )
        OrderContentFactory(
            order=order_b, offer=offer, share_article=None, amount=Decimal("5")
        )

        qs = OfferService.annotate_offers_with_ordered_amounts(
            Offer.objects.filter(pk=offer.pk)
        )
        assert qs.first().amount_ordered == Decimal("15")

    def test_filters_by_reseller(self, tenant):
        article = ShareArticleFactory()
        offer = OfferFactory(share_article=article, amount=Decimal("50"))
        r1 = ResellerFactory()
        r2 = ResellerFactory()
        o1 = OrderFactory(reseller=r1, year=2026, delivery_week=15, day_number=2)
        o2 = OrderFactory(reseller=r2, year=2026, delivery_week=15, day_number=2)
        OrderContentFactory(
            order=o1, offer=offer, share_article=None, amount=Decimal("10")
        )
        OrderContentFactory(
            order=o2, offer=offer, share_article=None, amount=Decimal("7")
        )

        qs = OfferService.annotate_offers_with_ordered_amounts(
            Offer.objects.filter(pk=offer.pk),
            reseller=r1,
        )
        assert qs.first().amount_ordered == Decimal("10")

    def test_filters_by_day(self, tenant):
        article = ShareArticleFactory()
        offer = OfferFactory(share_article=article, amount=Decimal("50"))
        reseller = ResellerFactory()
        o_day2 = OrderFactory(
            reseller=reseller, year=2026, delivery_week=15, day_number=2
        )
        o_day3 = OrderFactory(
            reseller=reseller, year=2026, delivery_week=15, day_number=3
        )
        OrderContentFactory(
            order=o_day2, offer=offer, share_article=None, amount=Decimal("8")
        )
        OrderContentFactory(
            order=o_day3, offer=offer, share_article=None, amount=Decimal("3")
        )

        qs = OfferService.annotate_offers_with_ordered_amounts(
            Offer.objects.filter(pk=offer.pk),
            delivery_day=2,
        )
        assert qs.first().amount_ordered == Decimal("8")


# ---------------------------------------------------------------------------
# copy_offers_to_next_week
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCopyOffersToNextWeek:
    def test_copies_to_next_week(self, tenant):
        offer = OfferFactory(
            year=2026,
            delivery_week=10,
            amount=Decimal("20"),
            is_finalized=True,
            finalized_at=timezone.now(),
            finalized_by=JasminUserFactory(),
        )

        result = OfferService.copy_offers_to_next_week([offer.pk])

        assert result["created_count"] == 1
        assert result["skipped_count"] == 0
        new_offer = Offer.objects.get(pk=result["created_ids"][0])
        assert new_offer.year == 2026
        assert new_offer.delivery_week == 11
        assert new_offer.is_finalized is False
        # The copy is a draft: the source's finalization stamp must not ride
        # along, neither the timestamp nor the user who finalized it.
        assert new_offer.finalized_at is None
        assert new_offer.finalized_by_id is None

    def test_copies_a_finalized_offer_without_a_finalizing_user(self, tenant):
        """``finalized_by`` is nullable — a source finalized by a job carries
        only the timestamp, and the copy must clear that too."""
        offer = OfferFactory(
            year=2026,
            delivery_week=10,
            amount=Decimal("20"),
            is_finalized=True,
            finalized_at=timezone.now(),
            finalized_by=None,
        )

        result = OfferService.copy_offers_to_next_week([offer.pk])

        new_offer = Offer.objects.get(pk=result["created_ids"][0])
        assert new_offer.is_finalized is False
        assert new_offer.finalized_at is None
        assert new_offer.finalized_by_id is None

    def test_skips_duplicate(self, tenant):
        article = ShareArticleFactory()
        group = OfferGroupFactory()
        offer = OfferFactory(
            year=2026,
            delivery_week=10,
            share_article=article,
            unit="KG",
            size="M",
            offer_group=group,
            amount=Decimal("20"),
        )
        # Already exists in next week
        OfferFactory(
            year=2026,
            delivery_week=11,
            share_article=article,
            unit="KG",
            size="M",
            offer_group=group,
            amount=Decimal("5"),
        )

        result = OfferService.copy_offers_to_next_week([offer.pk])

        assert result["created_count"] == 0
        assert result["skipped_count"] == 1

    def test_year_boundary(self, tenant):
        offer = OfferFactory(year=2026, delivery_week=52, amount=Decimal("10"))

        result = OfferService.copy_offers_to_next_week([offer.pk])

        assert result["created_count"] == 1
        new_offer = Offer.objects.get(pk=result["created_ids"][0])
        assert new_offer.year == 2026
        assert new_offer.delivery_week == 53

    def test_dedups_in_batch_duplicates(self, tenant):
        """Two source offers collapsing to the SAME target slot
        (same article/unit/size/group, same target week; one of them
        reseller-specific, which the slot constraint allows) must produce ONE copy,
        not two — the in-memory batch is deduped like the persisted-row
        check, since both would pass the exists() check (nothing persisted
        yet)."""
        article = ShareArticleFactory()
        group = OfferGroupFactory()
        a = OfferFactory(
            year=2026,
            delivery_week=10,
            share_article=article,
            unit="KG",
            size="M",
            offer_group=group,
            amount=Decimal("20"),
        )
        b = OfferFactory(
            year=2026,
            delivery_week=10,
            share_article=article,
            unit="KG",
            size="M",
            offer_group=group,
            reseller=ResellerFactory(),
            amount=Decimal("30"),
        )

        result = OfferService.copy_offers_to_next_week([a.pk, b.pk])

        assert result["created_count"] == 1
        assert result["skipped_count"] == 1
        assert (
            Offer.objects.filter(
                year=2026,
                delivery_week=11,
                share_article=article,
                unit="KG",
                size="M",
            ).count()
            == 1
        )

    def test_copies_past_another_groups_offer_for_the_same_article(self, tenant):
        article = ShareArticleFactory()
        group_a = OfferGroupFactory()
        group_b = OfferGroupFactory()
        OfferFactory(
            year=2026,
            delivery_week=11,
            share_article=article,
            unit="KG",
            size="M",
            offer_group=group_a,
        )
        offer_b = OfferFactory(
            year=2026,
            delivery_week=10,
            share_article=article,
            unit="KG",
            size="M",
            offer_group=group_b,
        )

        result = OfferService.copy_offers_to_next_week([offer_b.pk])

        assert result["created_count"] == 1
        assert result["skipped_count"] == 0
        new_offer = Offer.objects.get(pk=result["created_ids"][0])
        assert new_offer.offer_group_id == group_b.pk
        assert new_offer.delivery_week == 11

    def test_two_groups_offers_for_one_article_both_copied(self, tenant):
        article = ShareArticleFactory()
        offers = [
            OfferFactory(
                year=2026,
                delivery_week=10,
                share_article=article,
                unit="KG",
                size="M",
                offer_group=OfferGroupFactory(),
            )
            for _ in range(2)
        ]

        result = OfferService.copy_offers_to_next_week([o.pk for o in offers])

        assert result["created_count"] == 2
        assert result["skipped_count"] == 0
        assert set(
            Offer.objects.filter(
                year=2026, delivery_week=11, share_article=article
            ).values_list("offer_group_id", flat=True)
        ) == {o.offer_group_id for o in offers}


# ---------------------------------------------------------------------------
# copy_offers_to_offer_group
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCopyOffersToOfferGroup:
    def test_copies_to_group(self, tenant):
        group = OfferGroupFactory()
        offer = OfferFactory(
            year=2026,
            delivery_week=15,
            amount=Decimal("10"),
            is_finalized=True,
            finalized_at=timezone.now(),
            finalized_by=JasminUserFactory(),
        )

        result = OfferService.copy_offers_to_offer_group(
            [offer.pk],
            year=2026,
            delivery_week=15,
            offer_group=group.pk,
        )

        assert result["created_count"] == 1
        new_offer = Offer.objects.get(pk=result["created_ids"][0])
        assert new_offer.offer_group_id == group.pk
        assert new_offer.is_finalized is False
        assert new_offer.finalized_at is None
        assert new_offer.finalized_by_id is None

    def test_skips_existing_in_group(self, tenant):
        article = ShareArticleFactory()
        group = OfferGroupFactory()
        offer = OfferFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            unit="KG",
            size="M",
            amount=Decimal("10"),
        )
        OfferFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            unit="KG",
            size="M",
            amount=Decimal("5"),
            offer_group=group,
        )

        result = OfferService.copy_offers_to_offer_group(
            [offer.pk],
            year=2026,
            delivery_week=15,
            offer_group=group.pk,
        )

        assert result["created_count"] == 0
        assert result["skipped_count"] == 1

    def test_an_offer_of_another_week_is_skipped_not_copied(self, tenant):
        # The already-present check looks in the requested week; copying an
        # offer of another week would write where nothing was checked.
        article = ShareArticleFactory()
        group = OfferGroupFactory()
        other_week = OfferFactory(
            year=2026, delivery_week=16, share_article=article, unit="KG", size="M"
        )
        OfferFactory(
            year=2026,
            delivery_week=16,
            share_article=article,
            unit="KG",
            size="M",
            offer_group=group,
        )

        result = OfferService.copy_offers_to_offer_group(
            [other_week.pk], year=2026, delivery_week=15, offer_group=group.pk
        )

        assert result["created_count"] == 0
        assert result["skipped_count"] == 1
        assert Offer.objects.filter(offer_group=group, delivery_week=16).count() == 1


# ---------------------------------------------------------------------------
# create_offers
# ---------------------------------------------------------------------------
def _mock_stock_empty(year, delivery_week, day_number, storage=None):
    """Return empty stock map."""
    return {}


def _make_stock_mock(stock_entries: dict[tuple, Decimal]):
    """
    Build a mock for StockService.get_theoretical_current_stock.

    stock_entries: dict keyed by (share_article_id, unit, size) with Decimal values.
    Each becomes an uncounted entry marked for_resellers=True, its balance a float
    as StockService hands it out.
    """

    def _mock(year, delivery_week, day_number, storage=None):
        result = {}
        for (share_article_id, unit, size), amount in stock_entries.items():
            key = (share_article_id, unit, size, None)
            result[key] = {
                "theoretical_current_stock": float(amount),
                "current_stock_amount": None,
                "for_resellers": True,
            }
        return result

    return _mock


@pytest.mark.django_db
class TestCreateOffers:
    """Tests for OfferService.create_offers (automatic offer creation from forecasts)."""

    @pytest.fixture(autouse=True)
    def _clean_offer_group_slate(self, tenant):
        # These tests assert exact offer / offer-group counts; the per-tenant
        # default offer group seeded by migration 0014 would add one extra
        # group and offset every count. Start from a clean slate.
        from apps.commissioning.models import OfferGroup

        OfferGroup.objects.all().delete()

    @staticmethod
    def _make_article(**kwargs):
        """Create a ShareArticle with sensible reseller defaults."""
        defaults = {
            "default_commissioning_unit": "KG",
            "default_kg_per_pu_reseller": Decimal("5.000"),
        }
        defaults.update(kwargs)
        return ShareArticleFactory(**defaults)

    @staticmethod
    def _make_pricing(article, **kwargs):
        """Create a ShareArticleNetPrice with all order pricing fields set."""
        defaults = {
            "share_article": article,
            "net_price_for_orders_kg_1": Decimal("3.00"),
            "net_price_for_orders_kg_2": Decimal("2.50"),
            "net_price_for_orders_kg_3": Decimal("2.00"),
        }
        defaults.update(kwargs)
        return ShareArticleNetPriceFactory(**defaults)

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_a_composed_size_needs_what_its_boxes_hold(
        self, _mock, tenant, clock_in_factory_week
    ):
        """10 small and 20 large shares, a large one packed as two small boxes:
        50 boxes of 1 kg leave 10 of the 60 kg for the resellers."""
        article = self._make_article()
        self._make_pricing(article)
        OfferGroupFactory()
        day = SharesDeliveryDayFactory(day_number=2, default_packing_day=2)
        station_day = DeliveryStationDayFactory(delivery_day=day)
        share_type = ShareTypeFactory(share_option="HARVEST_SHARE")
        small = ShareTypeVariationFactory(share_type=share_type, size="S")
        large = ShareTypeVariationFactory(
            share_type=share_type, size="L", variation_type="virtual"
        )
        VirtualVariationComponent.objects.create(
            virtual_variation=large, physical_variation=small, quantity=2
        )
        for variation, quantity in ((small, 10), (large, 20)):
            share = ShareFactory(
                year=2026,
                delivery_week=15,
                delivery_day=day,
                share_type_variation=variation,
            )
            ShareDeliveryFactory(
                share=share,
                delivery_station_day=station_day,
                subscription=SubscriptionFactory(
                    share_type_variation=variation,
                    quantity=quantity,
                    default_delivery_station_day=station_day,
                ),
            )
            if variation == small:
                ShareContentFactory(
                    share=share,
                    share_article=article,
                    delivery_station=station_day.delivery_station,
                    amount=Decimal("1"),
                    unit="KG",
                    size="M",
                )
        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=60,
            unit="KG",
            size="M",
        )

        OfferService.create_offers(2026, 15)

        # 10 kg in packaging units of 5 kg.
        assert Offer.objects.get().amount == Decimal("2")

    # --- basic happy path ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_for_all_resellers_creates_offer_in_every_group(self, _mock, tenant):
        """Forecast with for_all_resellers=True → offer created in EVERY offer group."""
        article = self._make_article()
        self._make_pricing(article)

        g1 = OfferGroupFactory()
        g2 = OfferGroupFactory()

        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=100,
            unit="KG",
            size="M",
        )

        result = OfferService.create_offers(2026, 15)

        assert result["created_count"] == 2
        offers = list(Offer.objects.all())
        assert len(offers) == 2
        assert {o.offer_group_id for o in offers} == {g1.pk, g2.pk}
        for o in offers:
            assert o.share_article == article
            assert o.unit == "KG"
            assert o.size == "M"
            assert o.amount == Decimal(100) / Decimal("5.000")
            assert o.price_1 == Decimal("3.00")
            assert o.price_2 == Decimal("2.50")
            assert o.price_3 == Decimal("2.00")
            assert o.is_finalized is False

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_pricing_is_batched_not_per_offer(self, _mock, tenant):
        # Pricing must be resolved in ONE bulk query, not one
        # get_pricing_on_date lookup per created offer (which scaled O(offers)).
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        OfferGroupFactory()
        OfferGroupFactory()
        for _ in range(3):
            article = self._make_article()
            self._make_pricing(article)
            ForecastFactory(
                share_article=article,
                for_all_resellers=True,
                amount=100,
                unit="KG",
                size="M",
            )

        with CaptureQueriesContext(connection) as ctx:
            result = OfferService.create_offers(2026, 15)

        assert result["created_count"] == 6  # 3 articles × 2 groups
        pricing_queries = [
            q
            for q in ctx.captured_queries
            if "sharearticlenetprice" in q["sql"].lower()
        ]
        # One batched pricing query — NOT one per created offer (would be 6).
        assert len(pricing_queries) <= 1, (
            f"expected batched pricing, got {len(pricing_queries)} queries"
        )

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_missing_conversion_factor_falls_back_to_forecast_unit(self, _mock, tenant):
        """When the per-size unit-conversion factor is missing, the offer is
        created in the ORIGINAL forecast unit rather than being skipped."""
        # default_commissioning_unit=KG but NO kg_per_piece_M → PCS→KG conversion
        # is impossible. A PU factor for PCS lets the fallback offer still be made.
        article = self._make_article(
            default_commissioning_unit="KG",
            default_pieces_per_pu_reseller=Decimal("10.000"),
        )
        self._make_pricing(article)
        OfferGroupFactory()
        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=100,
            unit="PCS",
            size="M",
        )

        result = OfferService.create_offers(2026, 15)

        assert result["created_count"] == 1
        offer = Offer.objects.get()
        assert offer.unit == "PCS"  # original forecast unit — NOT skipped
        assert offer.amount == Decimal(100) / Decimal("10.000")

    # --- one article forecast in two units ---

    def _offers_from_50_kg_and_100_pieces(
        self, *, offer_unit, needed_kg="0", stock_kg="0", kg_per_piece="0.5"
    ) -> dict[str, Decimal]:
        """The offered packaging units per unit: 5 kg or 10 pieces each."""
        article = self._make_article(
            default_commissioning_unit=offer_unit,
            default_pieces_per_pu_reseller=Decimal("10.000"),
            kg_per_piece_M=kg_per_piece and Decimal(kg_per_piece),
            pieces_per_kg_M=None,
        )
        self._make_pricing(article)
        OfferGroupFactory()
        for amount, unit in ((50, "KG"), (100, "PCS")):
            ForecastFactory(
                share_article=article,
                for_all_resellers=True,
                amount=amount,
                unit=unit,
                size="M",
            )
        key = (article.id, "KG", "M")
        with (
            mock.patch(
                "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
                side_effect=_make_stock_mock({key: Decimal(stock_kg)}),
            ),
            mock.patch.object(
                OfferService,
                "_calculate_share_content_amounts",
                return_value={key: Decimal(needed_kg)},
            ),
        ):
            OfferService.create_offers(2026, 15)
        return dict(Offer.objects.values_list("unit", "amount"))

    @pytest.mark.parametrize(
        ("needed_kg", "stock_kg", "packaging_units"),
        [
            ("0", "0", "20"),
            # More than either forecast alone, less than both together.
            ("60", "0", "8"),
            ("60", "10", "10"),
        ],
    )
    def test_the_default_commissioning_unit_adds_the_forecasts_up(
        self, tenant, needed_kg, stock_kg, packaging_units
    ):
        offers = self._offers_from_50_kg_and_100_pieces(
            offer_unit="KG", needed_kg=needed_kg, stock_kg=stock_kg
        )

        assert offers == {"KG": Decimal(packaging_units)}

    @pytest.mark.parametrize(
        ("needed_kg", "stock_kg", "expected"),
        [
            ("0", "0", {"KG": "10", "PCS": "10"}),
            # Stock and need count once, for the offer in their own unit.
            ("20", "10", {"KG": "8", "PCS": "10"}),
            # 10 kg more than the kilos hold are 20 of the 100 pieces.
            ("60", "0", {"PCS": "8"}),
            ("100", "0", {}),
        ],
    )
    def test_without_a_default_commissioning_unit_each_unit_gets_an_offer(
        self, tenant, needed_kg, stock_kg, expected
    ):
        offers = self._offers_from_50_kg_and_100_pieces(
            offer_unit=None, needed_kg=needed_kg, stock_kg=stock_kg
        )

        assert offers == {unit: Decimal(amount) for unit, amount in expected.items()}

    def test_a_forecast_without_a_weight_keeps_an_offer_of_its_own(self, tenant):
        offers = self._offers_from_50_kg_and_100_pieces(
            offer_unit="KG", needed_kg="20", kg_per_piece=None
        )

        assert offers == {"KG": Decimal("6"), "PCS": Decimal("10")}

    # --- query-count lock ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_query_count_scale_invariant_in_offer_group_count(self, _mock, tenant):
        """Forecast preloading and the existing-offer idempotency check are
        batched once for the whole run, so adding offer groups must NOT add
        proportional queries. An amount=0 ``for_all_resellers`` forecast makes
        every group see the item but create nothing (total_available <= 0),
        isolating the preload / exists N+1 from the necessary per-offer
        INSERT."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        article = self._make_article()
        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=Decimal("0"),
            unit="KG",
            size="M",
        )

        for _ in range(2):
            OfferGroupFactory()
        with CaptureQueriesContext(connection) as small_ctx:
            small = OfferService.create_offers(2026, 15)

        for _ in range(4):
            OfferGroupFactory()
        with CaptureQueriesContext(connection) as large_ctx:
            large = OfferService.create_offers(2026, 15)

        # Non-vacuity: every group was processed and skipped the amount=0 item
        # (nothing created), so the per-group loop genuinely ran.
        assert small["created_count"] == 0
        assert large["created_count"] == 0
        assert len(large["skipped_offers"]) >= 6

        delta = len(large_ctx.captured_queries) - len(small_ctx.captured_queries)
        assert delta <= 3, (
            f"create_offers N+1 suspected: 2 groups -> "
            f"{len(small_ctx.captured_queries)} queries, 6 groups -> "
            f"{len(large_ctx.captured_queries)} queries (delta {delta})."
        )

    # --- ForecastOfferGroup linking ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_linked_forecast_creates_offer_only_in_linked_group(self, _mock, tenant):
        """Forecast linked via ForecastOfferGroup (for_all_resellers=False) → offer only in that group."""
        article = self._make_article()
        self._make_pricing(article)

        g1 = OfferGroupFactory()
        _g2 = OfferGroupFactory()

        forecast = ForecastFactory(
            share_article=article,
            for_all_resellers=False,
            amount=50,
            unit="KG",
            size="M",
        )
        ForecastOfferGroup.objects.create(forecast=forecast, offer_group=g1)

        result = OfferService.create_offers(2026, 15)

        assert result["created_count"] == 1
        offer = Offer.objects.get()
        assert offer.offer_group == g1
        assert offer.share_article == article

    # --- forecast NOT linked and NOT for_all_resellers → no offers ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_no_reseller_flag_and_no_link_creates_nothing(self, _mock, tenant):
        """Forecast with for_all_resellers=False and no ForecastOfferGroup → no offer."""
        article = self._make_article()
        self._make_pricing(article)
        OfferGroupFactory()

        ForecastFactory(
            share_article=article,
            for_all_resellers=False,
            amount=50,
            unit="KG",
            size="M",
        )

        result = OfferService.create_offers(2026, 15)

        assert result["created_count"] == 0
        assert Offer.objects.count() == 0

    # --- stock adds to available amount ---

    def test_stock_adds_to_forecast(self, tenant):
        """Stock for_resellers=True is added to forecast amount."""
        article = self._make_article()
        self._make_pricing(article)
        OfferGroupFactory()

        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=20,
            unit="KG",
            size="M",
        )

        stock_mock = _make_stock_mock({(article.id, "KG", "M"): Decimal("30")})
        with mock.patch(
            "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
            side_effect=stock_mock,
        ):
            result = OfferService.create_offers(2026, 15)

        assert result["created_count"] == 1
        offer = Offer.objects.get()
        # total_available = 20 (forecast) + 30 (stock) = 50
        # amount_pu = 50 / 5 = 10
        assert offer.amount == Decimal("50") / Decimal("5.000")

    # --- total_available <= 0 → skipped ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_skips_when_amount_pu_less_than_one(self, _mock, tenant):
        """Offer is skipped when amount in PU is less than 1."""
        article = self._make_article(default_kg_per_pu_reseller=Decimal("100.000"))
        self._make_pricing(article)
        OfferGroupFactory()

        # amount=1 and default_kg_per_pu_reseller=100 → 1/100 = 0.01 PU < 1
        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=1,
            unit="KG",
            size="M",
        )

        result = OfferService.create_offers(2026, 15)
        assert result["created_count"] == 0
        assert result["skipped_count"] >= 1

    # --- duplicate is skipped ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_skips_duplicate_offer(self, _mock, tenant):
        """Already-existing offer for same article/unit/size/group/week → skipped."""
        article = self._make_article()
        self._make_pricing(article)
        group = OfferGroupFactory()

        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=100,
            unit="KG",
            size="M",
        )

        # Pre-create the offer
        OfferFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            unit="KG",
            size="M",
            offer_group=group,
        )

        result = OfferService.create_offers(2026, 15)
        assert result["created_count"] == 0
        assert result["skipped_count"] >= 1
        # Still only the original offer
        assert Offer.objects.count() == 1

    # --- no offer groups → early return ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_no_offer_groups_returns_zero(self, _mock, tenant):
        """No OfferGroups → returns immediately with created_count=0."""
        article = self._make_article()
        self._make_pricing(article)

        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=100,
            unit="KG",
            size="M",
        )

        result = OfferService.create_offers(2026, 15)
        assert result["created_count"] == 0

    # --- pricing is applied correctly ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_prices_from_share_article_net_price(self, _mock, tenant):
        """Offer prices come from ShareArticleNetPrice for the correct unit."""
        article = self._make_article(
            default_commissioning_unit="PCS",
            default_pieces_per_pu_reseller=Decimal("10.000"),
        )
        ShareArticleNetPriceFactory(
            share_article=article,
            net_price_for_orders_pieces_1=Decimal("1.50"),
            net_price_for_orders_pieces_2=Decimal("1.20"),
            net_price_for_orders_pieces_3=Decimal("1.00"),
        )

        OfferGroupFactory()
        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=100,
            unit="PCS",
            size="M",
        )

        result = OfferService.create_offers(2026, 15)
        assert result["created_count"] == 1
        offer = Offer.objects.get()
        assert offer.unit == "PCS"
        assert offer.price_1 == Decimal("1.50")
        assert offer.price_2 == Decimal("1.20")
        assert offer.price_3 == Decimal("1.00")
        assert offer.amount_per_pu == Decimal("10.000")

    # --- amount_per_pu and PU conversion ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_pu_conversion_kg(self, _mock, tenant):
        """Amount is converted to PU using default_kg_per_pu_reseller."""
        article = self._make_article(default_kg_per_pu_reseller=Decimal("2.500"))
        self._make_pricing(article)
        OfferGroupFactory()

        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=25,
            unit="KG",
            size="M",
        )

        result = OfferService.create_offers(2026, 15)
        assert result["created_count"] == 1
        offer = Offer.objects.get()
        # 25 KG / 2.5 KG per PU = 10 PU
        assert offer.amount == Decimal("25") / Decimal("2.500")
        assert offer.amount_per_pu == Decimal("2.500")

    # --- the article's description is copied whole ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_copies_the_longest_article_description(self, _mock, tenant):
        """An offer takes the article's description at its full allowed length."""
        description = "x" * ShareArticle._meta.get_field("description").max_length
        article = self._make_article(
            default_kg_per_pu_reseller=Decimal("2.500"), description=description
        )
        self._make_pricing(article)
        OfferGroupFactory()
        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=25,
            unit="KG",
            size="M",
        )

        result = OfferService.create_offers(2026, 15)

        assert result["created_count"] == 1
        assert Offer.objects.get().description == description

    # --- no PU conversion attribute → skipped ---

    @mock.patch(
        "apps.commissioning.services.stock_service.StockService.get_theoretical_current_stock",
        side_effect=_mock_stock_empty,
    )
    def test_skips_when_no_pu_conversion(self, _mock, tenant):
        """If PU conversion attr is not set (0 or None), the offer is skipped."""
        article = self._make_article(
            default_kg_per_pu_reseller=None,
        )
        self._make_pricing(article)
        OfferGroupFactory()

        ForecastFactory(
            share_article=article,
            for_all_resellers=True,
            amount=100,
            unit="KG",
            size="M",
        )

        result = OfferService.create_offers(2026, 15)
        assert result["created_count"] == 0
        assert result["skipped_count"] >= 1


# ---------------------------------------------------------------------------
# bulk_send_offers_via_email — render-context contract
# ---------------------------------------------------------------------------
@pytest.fixture
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _sendable_offer(offer_group, *resellers) -> None:
    """An offer the resellers may see, and a PDF of it for each of them."""
    OfferFactory(offer_group=offer_group, is_finalized=True, price_1=Decimal("2.50"))
    for reseller in resellers:
        OfferPdfFactory(offer_group=offer_group, reseller=reseller)


@pytest.mark.django_db
@pytest.mark.usefixtures("media_root")
class TestBulkSendOffersViaEmailContext:
    """The offer template references ``tenant_name``, ``reseller.name``,
    ``offer.period`` and ``offer_url``. Lock the context the service hands to
    ``send_email`` so it stops shipping a bare Reseller instance and a dead
    ``offer_url`` — and so the captured tenant context (the worker FakeTenant
    can't supply it) is threaded through. The order cutoff is per delivery
    day and enforced on the order sheet, so the email carries no single
    deadline."""

    def test_context_has_tenant_name_reseller_dict_period_and_url(self, tenant):
        offer_group = OfferGroupFactory()
        reseller = ResellerFactory(offer_group=offer_group)
        _sendable_offer(offer_group, reseller)

        email_ctx = {
            "tenant_name": "Test Coop",
            "tenant_language": "de",
            "bank_details": "DE12 / GENODEF1XXX",
            "frontend_base_url": "https://test.example.org",
        }

        with mock.patch(
            "apps.shared.tenants.email_service.EmailService.send_email",
            autospec=True,
            return_value=True,
        ) as send_email:
            result = OfferService.bulk_send_offers_via_email(
                reseller_ids=[str(reseller.id)],
                year=2026,
                delivery_week=15,
                offer_group=offer_group,
                email_ctx=email_ctx,
            )

        assert result["successful"] == 1
        assert send_email.call_count == 1
        kwargs = send_email.call_args.kwargs
        assert kwargs["slug"] == "commissioning.offer"
        assert kwargs["language"] == "de"
        # Linked to the reseller, whose GDPR export and erasure it belongs to.
        assert kwargs["related_object_type"] == "reseller"
        assert kwargs["related_object_id"] == str(reseller.id)
        ctx = kwargs["context"]
        assert ctx["tenant_name"] == "Test Coop"
        assert ctx["reseller"] == {"name": reseller.contact.name}
        # In the email's language: the tenant's German.
        assert ctx["offer"]["period"] == "KW 15/2026"
        # No single deadline — the cutoff is per delivery day and enforced
        # on the order sheet.
        assert "deadline" not in ctx["offer"]
        # A real link to the reseller's order sheet, not "".
        assert ctx["offer_url"] == (
            f"https://test.example.org/commissioning/customer-orders/{reseller.id}"
        )


class TestConvertAmount:
    """Between kg and pieces either of the article's two weights does, the one
    for the direction preferred; between kg and bunches the weight per bunch,
    and between pieces and bunches the pieces per bunch or a way through kg."""

    @pytest.mark.parametrize(
        ("weights", "from_unit", "to_unit", "expected"),
        [
            ({"pieces_per_kg_M": "5", "kg_per_piece_M": "0.25"}, "KG", "PCS", "50"),
            ({"kg_per_piece_M": "0.25"}, "KG", "PCS", "40"),
            ({"pieces_per_kg_M": "5", "kg_per_piece_M": "0.25"}, "PCS", "KG", "2.5"),
            ({"pieces_per_kg_M": "5"}, "PCS", "KG", "2"),
            ({"kg_per_bunch_M": "0.5"}, "KG", "BUNCH", "20"),
            ({"kg_per_bunch_M": "0.5"}, "BUNCH", "KG", "5"),
            ({"pieces_per_bunch_M": "4"}, "PCS", "BUNCH", "2.5"),
            ({"pieces_per_bunch_M": "4"}, "BUNCH", "PCS", "40"),
            ({"pieces_per_kg_M": "5", "kg_per_bunch_M": "0.5"}, "PCS", "BUNCH", "4"),
        ],
    )
    def test_converts(self, weights, from_unit, to_unit, expected):
        article = ShareArticle(
            **{key: Decimal(value) for key, value in weights.items()}
        )

        converted = OfferService._convert_amount(
            Decimal("10"), from_unit, to_unit, "M", article
        )

        assert converted == Decimal(expected)

    @pytest.mark.parametrize(
        ("from_unit", "to_unit"),
        [("KG", "PCS"), ("PCS", "KG"), ("KG", "BUNCH"), ("PCS", "BUNCH")],
    )
    def test_none_without_a_weight(self, from_unit, to_unit):
        converted = OfferService._convert_amount(
            Decimal("10"), from_unit, to_unit, "M", ShareArticle()
        )

        assert converted is None


class TestOfferPeriod:
    """The delivery week an offer email names, in the email's language."""

    def test_german(self):
        assert offer_period(24, 2026, "de") == "KW 24/2026"

    @pytest.mark.parametrize("language", ["en", None])
    def test_english_otherwise(self, language):
        assert offer_period(24, 2026, language) == "Week 24, 2026"


@pytest.mark.django_db
@pytest.mark.usefixtures("media_root")
class TestBulkSendOffersToANamelessReseller:
    EMAIL_CTX = {
        "tenant_name": "Test Coop",
        "tenant_language": "de",
        "bank_details": "",
        "frontend_base_url": "https://test.example.org",
    }

    def test_the_email_greets_without_a_name(self, tenant):
        offer_group = OfferGroupFactory()
        reseller = ResellerFactory(
            offer_group=offer_group,
            contact__company_name="",
            contact__first_name="",
            contact__last_name="",
        )
        _sendable_offer(offer_group, reseller)

        with mock.patch(
            "apps.shared.tenants.email_service.EmailService.send_email",
            autospec=True,
            return_value=True,
        ) as send_email:
            OfferService.bulk_send_offers_via_email(
                reseller_ids=[str(reseller.id)],
                year=2026,
                delivery_week=15,
                offer_group=offer_group,
                email_ctx=self.EMAIL_CTX,
            )

        assert send_email.call_args.kwargs["context"]["reseller"] == {"name": ""}

    def test_the_results_name_it_unknown(self, tenant):
        offer_group = OfferGroupFactory()
        reseller = ResellerFactory(
            offer_group=offer_group,
            contact__company_name="",
            contact__first_name="",
            contact__last_name="",
        )

        result = OfferService.bulk_send_offers_via_email(
            reseller_ids=[str(reseller.id)],
            year=2026,
            delivery_week=15,
            offer_group=offer_group,
            email_ctx=self.EMAIL_CTX,
        )

        assert [entry["reseller_name"] for entry in result["results"]] == ["Unknown"]


# ---------------------------------------------------------------------------
# bulk_send_offers_via_email — progress denominator reconciliation
# ---------------------------------------------------------------------------
@pytest.mark.django_db
@pytest.mark.usefixtures("media_root")
class TestBulkSendOffersProgress:
    """A requested reseller id that isn't in the offer group must still be
    counted (as a failed result) so the progress bar reaches 100% and the
    office sees why it was skipped — not a job that silently looks stuck."""

    def test_id_outside_offer_group_is_a_failed_result_and_total_reconciles(
        self, tenant
    ):
        offer_group = OfferGroupFactory()
        reseller = ResellerFactory(offer_group=offer_group)
        _sendable_offer(offer_group, reseller)
        # A reseller that exists but belongs to a DIFFERENT group → dropped by
        # the offer_group filter.
        other = ResellerFactory(offer_group=OfferGroupFactory())

        progress: list[dict] = []

        with mock.patch(
            "apps.shared.tenants.email_service.EmailService.send_email",
            autospec=True,
            return_value=True,
        ):
            result = OfferService.bulk_send_offers_via_email(
                reseller_ids=[str(reseller.id), str(other.id)],
                year=2026,
                delivery_week=15,
                offer_group=offer_group,
                progress_cb=progress.append,
            )

        # Denominator counts BOTH requested ids; one sent, one skipped.
        assert result["total_processed"] == 2
        assert result["successful"] == 1
        assert result["failed"] == 1
        assert result["successful"] + result["failed"] == result["total_processed"]

        skipped = [r for r in result["results"] if r["reseller_id"] == str(other.id)]
        assert len(skipped) == 1
        assert skipped[0]["success"] is False
        assert skipped[0]["error"] == "Reseller not in this offer group"
        assert skipped[0]["error_code"] == "not_in_offer_group"

        # The final emitted progress reaches 100% (processed == total).
        assert progress, "progress_cb should have been called"
        last = progress[-1]
        assert last["total"] == 2
        assert last["processed"] == 2
        assert last["processed"] == last["total"]
