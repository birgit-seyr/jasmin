"""Tests for DocumentationSummaryService."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

import pytest

from apps.commissioning.errors import DocumentedAmountDiffers
from apps.commissioning.models import Harvest
from apps.commissioning.services.documentation_stock import (
    calculate_theoretical_stock,
)
from apps.commissioning.services.documentation_summary_service import (
    DocumentationSummaryService,
)
from apps.commissioning.services.stock_service import StockService
from apps.commissioning.tests.factories import (
    AdditionalTheoreticalHarvestFactory,
    AdditionalTheoreticalPurchaseFactory,
    ForecastFactory,
    HarvestFactory,
    OrderContentFactory,
    PurchaseFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareContentFactory,
    StorageFactory,
    TheoreticalHarvestFactory,
    TheoreticalPurchaseFactory,
)


# ---------------------------------------------------------------------------
# _build_base_filter  (pure — no DB side-effects)
# ---------------------------------------------------------------------------
class TestBuildBaseFilter:
    def test_basic_filter(self):
        q = DocumentationSummaryService._build_base_filter(2026, 15)
        # Q object should contain year and delivery_week
        assert "year" in str(q)
        assert "delivery_week" in str(q)

    def test_with_day(self):
        q = DocumentationSummaryService._build_base_filter(2026, 15, day_number=2)
        assert "day" in str(q)


# ---------------------------------------------------------------------------
# _calculate_sums
# ---------------------------------------------------------------------------
class TestCalculateSums:
    def _mock_entry(
        self,
        amount,
        share_content=None,
        order_content=None,
        for_share=False,
        for_order=False,
    ):
        from unittest.mock import MagicMock

        entry = MagicMock()
        entry.amount = amount
        entry.share_content = share_content
        entry.order_content = order_content
        entry.for_share_content = for_share
        entry.for_order_content = for_order
        return entry

    def test_harvest_sums(self):
        theo = [
            self._mock_entry(10, share_content="sc1"),
            self._mock_entry(5, order_content="oc1", for_order=True),
        ]
        addl = [
            self._mock_entry(3, for_share=True),
            self._mock_entry(2, for_order=True),
        ]

        result = DocumentationSummaryService._calculate_sums(theo, addl, "harvest")
        theoretical_sum, additional_sum, t_share, t_order, a_share, a_order = result
        assert theoretical_sum == 15
        assert additional_sum == 5
        assert t_share == 10
        assert t_order == 5
        assert a_share == 3
        assert a_order == 2

    def test_purchase_sums(self):
        theo = [self._mock_entry(20)]
        addl = [self._mock_entry(8)]

        result = DocumentationSummaryService._calculate_sums(theo, addl, "purchase")
        assert result == (20, 8, None, None, None, None)


# ---------------------------------------------------------------------------
# _get_forecast_fields
# ---------------------------------------------------------------------------
class TestGetForecastFields:
    def test_returns_none_for_empty(self):
        assert DocumentationSummaryService._get_forecast_fields([]) == (
            None,
            None,
            None,
        )

    def test_extracts_from_first_entry(self):
        from unittest.mock import MagicMock

        entry = MagicMock()
        entry.forecast.bed_number = "B1"
        entry.forecast.note = "test note"
        entry.forecast.plot.name = "Field A"
        result = DocumentationSummaryService._get_forecast_fields([entry])
        assert result == ("B1", "test note", "Field A")

    @pytest.mark.django_db
    def test_a_forecast_without_a_plot_keeps_its_bed_number_and_note(self, tenant):
        forecast = ForecastFactory(
            plot=None, bed_number="7", note="erst die hintere Reihe"
        )
        entry = TheoreticalHarvestFactory(forecast=forecast)

        result = DocumentationSummaryService._get_forecast_fields([entry])

        assert result == ("7", "erst die hintere Reihe", None)

    @pytest.mark.django_db
    def test_an_entry_without_a_forecast_has_none_of_the_three(self, tenant):
        entry = TheoreticalHarvestFactory(forecast=None)

        assert DocumentationSummaryService._get_forecast_fields([entry]) == (
            None,
            None,
            None,
        )


# ---------------------------------------------------------------------------
# calculate_theoretical_stock
# ---------------------------------------------------------------------------
class TestCalculateTheoreticalStock:
    def test_empty_map_returns_zeros(self):
        (
            total,
            share_stock,
            order_stock,
        ) = calculate_theoretical_stock((1, "KG", "M", "stor-1"), {})
        assert total == 0
        assert share_stock == 0.0
        assert order_stock == 0.0

    def test_share_only_entry(self):
        stock_map = {
            (1, "KG", "M", "stor-1"): {
                "current_stock_amount": 50,
                "for_shares": True,
                "for_resellers": False,
            }
        }
        (
            total,
            share_stock,
            order_stock,
        ) = calculate_theoretical_stock((1, "KG", "M", "stor-1"), stock_map)
        assert total == 50
        assert share_stock == 50
        assert order_stock == 0

    def test_order_only_entry(self):
        stock_map = {
            (1, "KG", "M", "stor-1"): {
                "current_stock_amount": 30,
                "for_shares": False,
                "for_resellers": True,
            }
        }
        (
            total,
            share_stock,
            order_stock,
        ) = calculate_theoretical_stock((1, "KG", "M", "stor-1"), stock_map)
        assert total == 30
        assert order_stock == 30
        assert share_stock == 0


# ---------------------------------------------------------------------------
# get_summary (integration-level)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestGetSummary:
    @patch.object(
        DocumentationSummaryService,
        "_get_theoretical_stock_map",
        return_value={},
    )
    def test_harvest_summary(self, _mock_stock, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        sc = ShareContentFactory(share_article=article)

        _theo = TheoreticalHarvestFactory(
            year=2026,
            delivery_week=15,
            day_number=1,
            share_article=article,
            amount=Decimal("50"),
            storage=storage,
            share_content=sc,
        )
        _harvest = HarvestFactory(
            year=2026,
            delivery_week=15,
            day_number=1,
            share_article=article,
            amount=Decimal("45"),
            storage=storage,
        )

        result = DocumentationSummaryService.get_summary(
            year=2026, delivery_week=15, model="harvest"
        )

        assert len(result) >= 1
        entry = result[0]
        assert entry["share_article"] == article.pk
        assert entry["harvest_amount"] == Decimal("45")

    def test_returns_empty_when_no_actual(self, tenant):
        result = DocumentationSummaryService.get_summary(
            year=2026, delivery_week=99, model="harvest"
        )
        assert result == []

    @patch.object(
        DocumentationSummaryService,
        "_get_theoretical_stock_map",
        return_value={},
    )
    def test_purchase_summary(self, _mock_stock, tenant):
        article = ShareArticleFactory(is_purchased=True, organic_status="organic")
        storage = StorageFactory(is_short_term_harvest_storage=True)

        TheoreticalPurchaseFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            amount=Decimal("30"),
            storage=storage,
        )
        PurchaseFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            amount=Decimal("28"),
            storage=storage,
            # What the purchase itself stores is not what it shows.
            organic_status="conventional",
        )

        result = DocumentationSummaryService.get_summary(
            year=2026, delivery_week=15, model="purchase"
        )
        assert len(result) >= 1
        assert result[0]["purchase_amount"] == Decimal("28")
        assert result[0]["organic_status"] == "organic"
        # No seller, so no certificate.
        assert result[0]["organic_certificate_missing"] is True

    @patch.object(
        DocumentationSummaryService,
        "_get_theoretical_stock_map",
        return_value={},
    )
    def test_a_certified_sellers_organic_purchase_is_not_flagged(
        self, _mock_stock, tenant
    ):
        from isoweek import Week

        from apps.commissioning.models import OrganicCertificate
        from apps.commissioning.tests.factories import ResellerFactory

        article = ShareArticleFactory(is_purchased=True, organic_status="organic")
        seller = ResellerFactory()
        OrganicCertificate.objects.create(
            reseller=seller, valid_from=Week(2026, 1).monday()
        )
        PurchaseFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            amount=Decimal("28"),
            storage=StorageFactory(is_short_term_harvest_storage=True),
            seller=seller,
        )

        result = DocumentationSummaryService.get_summary(
            year=2026, delivery_week=15, model="purchase"
        )

        assert result[0]["organic_certificate_missing"] is False


# ---------------------------------------------------------------------------
# _get_grouping_key — pure helper, deterministic
# ---------------------------------------------------------------------------
class TestGetGroupingKey:
    def test_key_includes_storage_id_when_present(self):
        from unittest.mock import MagicMock

        entry = MagicMock()
        entry.share_article.id = "art-1"
        entry.unit = "KG"
        entry.size = "M"
        entry.day_number = 1
        entry.storage_id = "stor-1"

        key = DocumentationSummaryService._get_grouping_key(entry)
        assert key == ("art-1", "KG", "M", 1, "stor-1")


# ---------------------------------------------------------------------------
# _group_entries — combines theoretical / additional / actual under same key
# ---------------------------------------------------------------------------
class TestGroupEntries:
    """``_group_entries`` is pure: it only reads attributes off each entry
    (``share_article.id`` / ``.name``, ``unit``, ``size``, ``day_number``,
    ``storage_id``). MagicMocks are sufficient and avoid
    the factory-chain TimeBoundMixin overlap that bites real instances.
    """

    @staticmethod
    def _entry(
        *,
        share_article_id,
        share_article_name,
        unit,
        size,
        day_number,
        storage_id,
        **extra,
    ):
        from unittest.mock import MagicMock

        entry = MagicMock()
        entry.share_article.id = share_article_id
        entry.share_article.name = share_article_name
        entry.unit = unit
        entry.size = size
        entry.day_number = day_number
        entry.storage_id = storage_id
        for key, value in extra.items():
            setattr(entry, key, value)
        return entry

    def test_groups_by_share_article_unit_size_day_storage(self):
        """Entries with matching (share_article, unit, size, day, storage)
        end up in the same bucket; entries differing on any key get their
        own bucket."""
        # Bucket 1: one entry from each of the three input lists, all
        # sharing the same grouping key.
        theo_day1 = self._entry(
            share_article_id="art-1",
            share_article_name="Carrot",
            unit="KG",
            size="M",
            day_number=1,
            storage_id="stor-1",
        )
        addl_day1 = self._entry(
            share_article_id="art-1",
            share_article_name="Carrot",
            unit="KG",
            size="M",
            day_number=1,
            storage_id="stor-1",
        )
        actual_day1 = self._entry(
            share_article_id="art-1",
            share_article_name="Carrot",
            unit="KG",
            size="M",
            day_number=1,
            storage_id="stor-1",
        )
        # Bucket 2: same article + storage, different day → separate bucket.
        theo_day2 = self._entry(
            share_article_id="art-1",
            share_article_name="Carrot",
            unit="KG",
            size="M",
            day_number=2,
            storage_id="stor-1",
        )

        grouped = DocumentationSummaryService._group_entries(
            [theo_day1, theo_day2], [addl_day1], [actual_day1]
        )

        assert len(grouped) == 2

        day1_key = ("art-1", "KG", "M", 1, "stor-1")
        bucket = grouped[day1_key]
        assert len(bucket["theoretical_entries"]) == 1
        assert len(bucket["additional_entries"]) == 1
        assert len(bucket["actual_entries"]) == 1
        assert bucket["share_article_id"] == "art-1"
        assert bucket["share_article_name"] == "Carrot"
        assert bucket["unit"] == "KG"
        assert bucket["size"] == "M"

        day2_key = ("art-1", "KG", "M", 2, "stor-1")
        # The other-day bucket has only its theoretical entry — proves the
        # grouping really partitioned by ``day_number``.
        assert len(grouped[day2_key]["theoretical_entries"]) == 1
        assert grouped[day2_key]["additional_entries"] == []
        assert grouped[day2_key]["actual_entries"] == []


# ---------------------------------------------------------------------------
# bulk_set_as_expected / bulk_set_purchase_as_expected
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestBulkSetAsExpectedNoOpPaths:
    def test_empty_selected_data_is_noop(self, tenant):
        """No items → service is a no-op returning None without touching the
        DB. The view owns the 204; the service must be safe to call with an
        empty payload."""
        from apps.commissioning.models import Harvest

        result = DocumentationSummaryService.bulk_set_as_expected({"selectedData": []})
        assert result is None
        assert not Harvest.objects.exists()

    def test_missing_key_treated_as_empty(self, tenant):
        """``data.get("selectedData", [])`` — missing key behaves the same
        as empty list; defensive against partial payloads."""
        from apps.commissioning.models import Harvest

        result = DocumentationSummaryService.bulk_set_as_expected({})
        assert result is None
        assert not Harvest.objects.exists()

    def test_purchase_empty_selected_data_is_noop(self, tenant):
        from apps.commissioning.models import Purchase

        result = DocumentationSummaryService.bulk_set_purchase_as_expected(
            {"selectedData": []}
        )
        assert result == []
        assert not Purchase.objects.exists()


@pytest.mark.django_db
class TestBulkSetPurchaseAsExpectedIdempotent:
    """Re-running bulk_set_purchase_as_expected for the same slot must not
    append a second PURCHASE movement (the existing Purchase is found again;
    there is no DB uniqueness guard on the movement, so a plain create would
    double-count stock). Mirrors the harvest twin's upsert."""

    def _item(self, share_article, storage) -> dict:
        return {
            "year": 2026,
            "delivery_week": 15,
            "id": str(share_article.pk),
            "theoretical_purchase_amount": Decimal("12"),
            "theoretical_purchase_unit": "KG",
            "theoretical_purchase_size": "M",
            "storage": storage.id,
            "seller": None,
        }

    def test_rerun_does_not_duplicate_purchase_movement(self, tenant):
        from apps.commissioning.models import MovementShareArticle, Purchase

        share_article = ShareArticleFactory()
        storage = StorageFactory()
        item = self._item(share_article, storage)

        DocumentationSummaryService.bulk_set_purchase_as_expected(
            {"selectedData": [item]}
        )
        DocumentationSummaryService.bulk_set_purchase_as_expected(
            {"selectedData": [item]}
        )

        purchase = Purchase.objects.get(
            year=2026,
            delivery_week=15,
            share_article=share_article,
            unit="KG",
            size="M",
            storage=storage,
        )
        assert MovementShareArticle.objects.filter(purchase=purchase).count() == 1


@pytest.mark.django_db
class TestBulkSetAsExpectedNoRelocation:
    """Theoretical objects are short-term-locked (RequiresShortTermStorageMixin)
    and the storage picker is UI-restricted to that storage, so setting
    harvest-as-expected must NOT relocate the TheoreticalHarvest or its movement
    — only upsert the actual Harvest (relocating would be a no-op or an
    illegal write)."""

    def _item(self, share_article, storage):
        return {
            "year": 2026,
            "delivery_week": 15,
            "day_number": 1,
            "id": str(share_article.pk),
            "theoretical_harvest_amount": Decimal("12"),
            "theoretical_harvest_unit": "KG",
            "theoretical_harvest_size": "M",
            "storage": storage.id,
        }

    def test_theoretical_and_movement_not_relocated(self, tenant):
        from apps.commissioning.tests.factories import MovementShareArticleFactory

        article = ShareArticleFactory()
        short_term = StorageFactory(is_short_term_harvest_storage=True)
        other = StorageFactory()
        th = TheoreticalHarvestFactory(
            share_article=article,
            delivery_week=15,
            unit="KG",
            size="M",
            storage=short_term,
            share_content=None,
        )
        movement = MovementShareArticleFactory(
            theoretical_harvest=th,
            share_article=article,
            unit="KG",
            size="M",
            is_theoretical=True,
            storage=short_term,
            movement_type="HARVEST",
        )

        # Even with a non-short-term storage in the payload, the theoretical +
        # its movement stay put (only the actual Harvest lands on `other`).
        DocumentationSummaryService.bulk_set_as_expected(
            {"selectedData": [self._item(article, other)]}
        )

        th.refresh_from_db()
        movement.refresh_from_db()
        assert th.storage_id == short_term.id  # NOT relocated
        assert movement.storage_id == short_term.id  # movement untouched


@pytest.mark.django_db
class TestBulkSetAsExpectedStock:
    """Each row set as expected brings its article's stock to the amount set,
    whether or not a plan already counts there."""

    @staticmethod
    def _item(article, storage, amount):
        return {
            "year": 2026,
            "delivery_week": 15,
            "day_number": 1,
            "id": article.pk,
            "theoretical_harvest_amount": amount,
            "theoretical_harvest_unit": "KG",
            "theoretical_harvest_size": "M",
            "storage": storage.pk,
        }

    @staticmethod
    def _movement_amounts_and_balance(article):
        from apps.commissioning.models import CurrentStockBalance, MovementShareArticle

        amounts = MovementShareArticle.objects.filter(
            share_article=article, is_theoretical=False
        ).values_list("amount", flat=True)
        stock = CurrentStockBalance.objects.get(share_article=article)
        return list(amounts), stock.balance

    def test_rows_with_and_without_a_plan(self, tenant):
        from apps.commissioning.tests.factories import MovementShareArticleFactory
        from apps.commissioning.utils.iso_week_utils import make_noon_datetime

        planned, unplanned = ShareArticleFactory(), ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        MovementShareArticleFactory(
            theoretical_harvest=TheoreticalHarvestFactory(
                share_article=planned, share_content=None, storage=storage
            ),
            date=make_noon_datetime(2026, 15, 1),
            share_article=planned,
            amount=Decimal("30"),
            is_theoretical=True,
            storage=storage,
        )

        DocumentationSummaryService.bulk_set_as_expected(
            {
                "selectedData": [
                    self._item(planned, storage, Decimal("12")),
                    self._item(unplanned, storage, Decimal("7")),
                ]
            }
        )

        assert self._movement_amounts_and_balance(planned) == (
            [Decimal("-18")],
            Decimal("12"),
        )
        assert self._movement_amounts_and_balance(unplanned) == (
            [Decimal("7")],
            Decimal("7"),
        )

    def test_a_row_sent_twice_counts_once_with_its_last_amount(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)

        DocumentationSummaryService.bulk_set_as_expected(
            {
                "selectedData": [
                    self._item(article, storage, Decimal("12")),
                    self._item(article, storage, Decimal("7")),
                ]
            }
        )

        assert self._movement_amounts_and_balance(article) == (
            [Decimal("7")],
            Decimal("7"),
        )

    def test_another_amount_entered_meanwhile_refuses_every_row(self, tenant):
        # The free row sorts first, so it is written before the refusal.
        free, harvested = sorted(
            (ShareArticleFactory(), ShareArticleFactory()), key=lambda row: row.pk
        )
        storage = StorageFactory(is_short_term_harvest_storage=True)
        DocumentationSummaryService.bulk_set_as_expected(
            {"selectedData": [self._item(harvested, storage, Decimal("12"))]}
        )

        with pytest.raises(DocumentedAmountDiffers) as refusal:
            DocumentationSummaryService.bulk_set_as_expected(
                {
                    "selectedData": [
                        self._item(free, storage, Decimal("7")),
                        self._item(harvested, storage, Decimal("10")),
                    ]
                }
            )

        assert refusal.value.details == {"article": harvested.name}
        assert not Harvest.objects.filter(share_article=free).exists()
        assert Harvest.objects.get(share_article=harvested).amount == Decimal("12")
        assert self._movement_amounts_and_balance(harvested) == (
            [Decimal("12")],
            Decimal("12"),
        )

    def test_an_amount_entered_between_the_look_and_the_insert_is_kept(self, tenant):
        harvest = HarvestFactory(amount=Decimal("12"))
        item = self._item(harvest.share_article, harvest.storage, Decimal("10"))

        with (
            patch("django.db.models.query.QuerySet.first", return_value=None),
            pytest.raises(DocumentedAmountDiffers),
        ):
            DocumentationSummaryService.bulk_set_as_expected({"selectedData": [item]})

        harvest.refresh_from_db()
        assert harvest.amount == Decimal("12")

    def test_a_row_documented_as_nothing_keeps_its_zero(self, tenant):
        """A list loaded before the row was set to 0 still sends the plan."""
        harvest = HarvestFactory(amount=Decimal("0"))
        item = self._item(harvest.share_article, harvest.storage, Decimal("12"))

        with pytest.raises(DocumentedAmountDiffers):
            DocumentationSummaryService.bulk_set_as_expected({"selectedData": [item]})

        harvest.refresh_from_db()
        assert harvest.amount == Decimal("0")

    @pytest.mark.parametrize("stored", [None, Decimal("12")])
    def test_a_row_without_another_amount_is_set(self, tenant, stored):
        harvest = HarvestFactory(amount=stored)

        DocumentationSummaryService.bulk_set_as_expected(
            {
                "selectedData": [
                    self._item(harvest.share_article, harvest.storage, Decimal("12"))
                ]
            }
        )

        harvest.refresh_from_db()
        assert harvest.amount == Decimal("12")
        assert self._movement_amounts_and_balance(harvest.share_article) == (
            [Decimal("12")],
            Decimal("12"),
        )


@pytest.mark.django_db
class TestBulkSetPurchaseAssignsPurchaseDay:
    """bulk_set_purchase_as_expected must stamp the actual Purchase with
    PURCHASE_DAY (matching the TheoreticalPurchase), not leave day_number NULL."""

    def test_actual_purchase_gets_purchase_day(self, tenant):
        from apps.commissioning.constants import PURCHASE_DAY
        from apps.commissioning.models import Purchase

        article = ShareArticleFactory()
        storage = StorageFactory()
        DocumentationSummaryService.bulk_set_purchase_as_expected(
            {
                "selectedData": [
                    {
                        "year": 2026,
                        "delivery_week": 15,
                        "id": str(article.pk),
                        "theoretical_purchase_amount": Decimal("12"),
                        "theoretical_purchase_unit": "KG",
                        "theoretical_purchase_size": "M",
                        "storage": storage.id,
                    }
                ]
            }
        )

        purchase = Purchase.objects.get(
            year=2026,
            delivery_week=15,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
        )
        assert purchase.day_number == PURCHASE_DAY


# ---------------------------------------------------------------------------
# _get_or_create_actual_instance — used by add_additional_theoretical_amount
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestGetOrCreateActualInstance:
    def test_creates_when_no_matching_row(self, tenant):
        """No existing actual row with ``amount=None`` → create one."""
        from apps.commissioning.models import Harvest

        sa = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        common = {
            "year": 2026,
            "delivery_week": 15,
            "day_number": 1,
            "share_article": sa,
            "unit": "KG",
            "size": "M",
            "storage": storage,
        }

        before = Harvest.objects.filter(share_article=sa).count()
        instance = DocumentationSummaryService._get_or_create_actual_instance(
            Harvest, common
        )
        after = Harvest.objects.filter(share_article=sa).count()

        assert after == before + 1
        assert instance.amount is None  # placeholder marker
        assert instance.share_article_id == sa.id

    def test_returns_existing_row(self, tenant):
        """If a placeholder row (``amount=None``) already exists for the
        key, reuse it instead of creating a duplicate — caller relies on
        this for idempotent ``add_additional_theoretical_amount`` flows."""
        from apps.commissioning.models import Harvest

        sa = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        existing = HarvestFactory(
            share_article=sa,
            unit="KG",
            size="M",
            day_number=1,
            storage=storage,
            amount=None,
        )
        common = {
            "year": existing.year,
            "delivery_week": existing.delivery_week,
            "day_number": 1,
            "share_article": sa,
            "unit": "KG",
            "size": "M",
            "storage": storage,
        }

        instance = DocumentationSummaryService._get_or_create_actual_instance(
            Harvest, common
        )

        assert instance.pk == existing.pk
        assert Harvest.objects.filter(share_article=sa).count() == 1

    def test_returns_the_documented_purchase_of_the_slot(self, tenant):
        """A purchase already documented from the seller is the slot's row: a
        second one would break the seller's uniqueness."""
        from apps.commissioning.models import Purchase

        sa = ShareArticleFactory(is_purchased=True)
        seller = ResellerFactory()
        common = {
            "year": 2026,
            "delivery_week": 15,
            "day_number": 1,
            "share_article": sa,
            "unit": "KG",
            "size": "M",
            "storage": StorageFactory(is_short_term_harvest_storage=True),
            "seller": seller,
        }
        documented = PurchaseFactory(amount=Decimal("5"), **common)

        instance = DocumentationSummaryService._get_or_create_actual_instance(
            Purchase, common
        )

        assert instance.pk == documented.pk
        assert Purchase.objects.filter(share_article=sa).count() == 1

    def test_a_documented_harvest_is_not_handed_back(self, tenant):
        """Only a purchase's documented row takes an additional amount; a
        documented harvest stays as it is, and the add is refused."""
        from django.db import IntegrityError, transaction

        from apps.commissioning.models import Harvest

        sa = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        documented = HarvestFactory(
            share_article=sa,
            unit="KG",
            size="M",
            day_number=1,
            storage=storage,
            amount=Decimal("4"),
        )
        common = {
            "year": documented.year,
            "delivery_week": documented.delivery_week,
            "day_number": 1,
            "share_article": sa,
            "unit": "KG",
            "size": "M",
            "storage": storage,
        }

        with pytest.raises(IntegrityError), transaction.atomic():
            DocumentationSummaryService._get_or_create_actual_instance(Harvest, common)

        assert Harvest.objects.filter(share_article=sa).count() == 1


# ---------------------------------------------------------------------------
# _update_model_specific_fields — pure-ish, just needs an instance + dict
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestUpdateModelSpecificFields:
    def test_harvest_sets_amount_per_pu_and_crate(self, tenant):
        from apps.commissioning.tests.factories import CrateFactory

        crate = CrateFactory()
        sa = ShareArticleFactory()
        harvest = HarvestFactory(share_article=sa)

        DocumentationSummaryService._update_model_specific_fields(
            harvest,
            {"amount_per_pu": 12, "harvesting_crate": str(crate.id)},
            "harvest",
        )

        assert harvest.amount_per_pu == 12
        assert harvest.harvesting_crate_id == crate.id

    def test_purchase_sets_amount_per_pu_no_crate(self, tenant):
        """Purchases have ``amount_per_pu`` but no harvesting_crate concept
        — the field setter must skip the crate branch silently."""
        sa = ShareArticleFactory(is_purchased=True)
        purchase = PurchaseFactory(share_article=sa)

        DocumentationSummaryService._update_model_specific_fields(
            purchase, {"amount_per_pu": 8}, "purchase"
        )

        assert purchase.amount_per_pu == 8
        # No ``harvesting_crate`` attr touched.

    def test_keys_left_out_keep_the_harvests_values(self, tenant):
        from apps.commissioning.tests.factories import CrateFactory

        crate = CrateFactory()
        harvest = HarvestFactory(amount_per_pu=Decimal("12"), harvesting_crate=crate)

        DocumentationSummaryService._update_model_specific_fields(
            harvest, {}, "harvest"
        )

        assert harvest.amount_per_pu == 12
        assert harvest.harvesting_crate_id == crate.id

    def test_a_key_left_out_keeps_the_purchases_amount_per_pu(self, tenant):
        purchase = PurchaseFactory(amount_per_pu=Decimal("8"))

        DocumentationSummaryService._update_model_specific_fields(
            purchase, {}, "purchase"
        )

        assert purchase.amount_per_pu == 8

    def test_an_explicit_null_clears_both_fields(self, tenant):
        from apps.commissioning.tests.factories import CrateFactory

        harvest = HarvestFactory(
            amount_per_pu=Decimal("12"), harvesting_crate=CrateFactory()
        )

        DocumentationSummaryService._update_model_specific_fields(
            harvest, {"amount_per_pu": None, "harvesting_crate": None}, "harvest"
        )

        assert harvest.amount_per_pu == 0
        assert harvest.harvesting_crate is None

    def test_washamount_is_a_no_op(self, tenant):
        """The ``model in ["harvest", "purchase"]`` guard means
        washamount / cleanamount instances must not be mutated."""
        from unittest.mock import MagicMock

        instance = MagicMock()
        instance.amount_per_pu = "untouched"

        DocumentationSummaryService._update_model_specific_fields(
            instance, {"amount_per_pu": 99}, "washamount"
        )
        # Field was NOT set — the value remains whatever was there.
        assert instance.amount_per_pu == "untouched"


@pytest.mark.django_db
class TestUpdateAdditionalPurchaseSellerScoping:
    """update_additional_theoretical_amount must scope the
    AdditionalTheoreticalPurchase upsert by seller (matching the add path), else
    a seller-blind update mutates the wrong seller's row or raises
    MultipleObjectsReturned when several sellers share the other dimensions."""

    def test_update_touches_only_the_matching_seller(self, tenant):
        from apps.commissioning.constants import PURCHASE_DAY

        article = ShareArticleFactory(is_purchased=True)
        storage = StorageFactory(is_short_term_harvest_storage=True)
        seller_a = ResellerFactory()
        seller_b = ResellerFactory()
        common = dict(
            year=2026,
            delivery_week=15,
            day_number=PURCHASE_DAY,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
        )
        purchase = PurchaseFactory(seller=seller_a, amount=Decimal("5.00"), **common)
        add_a = AdditionalTheoreticalPurchaseFactory(
            seller=seller_a, amount=Decimal("1.00"), **common
        )
        add_b = AdditionalTheoreticalPurchaseFactory(
            seller=seller_b, amount=Decimal("2.00"), **common
        )

        # Must not raise MultipleObjectsReturned and must touch ONLY seller A.
        DocumentationSummaryService.update_additional_theoretical_amount(
            {"amount": "9.00"}, purchase.id, "purchase"
        )

        add_a.refresh_from_db()
        add_b.refresh_from_db()
        assert add_a.amount == Decimal("9.00")
        assert add_b.amount == Decimal("2.00")


@pytest.mark.django_db
class TestAdditionalAmountPerStorage:
    """An additional amount is kept per storage: once another storage is the
    short-term harvest storage, a new amount goes there and the one in the old
    storage stays."""

    @staticmethod
    def _add(article, model, amount, seller=None):
        DocumentationSummaryService.add_additional_theoretical_amount(
            {
                "year": 2026,
                "delivery_week": 15,
                "day_number": 1,
                "share_article": article.pk,
                "unit": "KG",
                "size": "M",
                "seller": seller.pk if seller else None,
                "amount_share_content" if model == "harvest" else "amount": amount,
            },
            model,
        )

    @staticmethod
    def _make_another_storage_short_term(storage):
        storage.is_short_term_harvest_storage = False
        storage.save()
        return StorageFactory(is_short_term_harvest_storage=True)

    @staticmethod
    def _rows_and_movements(article, model):
        from apps.commissioning.models import MovementShareArticle

        rows = DocumentationSummaryService.MODEL_MAPPING[model]["additional"]
        return tuple(
            sorted(
                entries.filter(share_article=article).values_list(
                    "storage_id", "amount"
                )
            )
            for entries in (rows.objects, MovementShareArticle.objects)
        )

    def test_a_harvest_amount_after_the_storage_changed(self, tenant):
        article = ShareArticleFactory()
        old = StorageFactory(is_short_term_harvest_storage=True)
        self._add(article, "harvest", 3)
        new = self._make_another_storage_short_term(old)

        self._add(article, "harvest", 5)

        rows, movements = self._rows_and_movements(article, "harvest")
        # Every add writes the amount for the shares and the one for orders.
        assert rows == sorted([(old.pk, 0), (old.pk, 3), (new.pk, 0), (new.pk, 5)])
        assert movements == sorted([(old.pk, 3), (new.pk, 5)])

    @pytest.mark.parametrize("has_seller", [True, False], ids=["seller", "no-seller"])
    def test_a_purchase_amount_after_the_storage_changed(self, tenant, has_seller):
        article = ShareArticleFactory(is_purchased=True)
        seller = ResellerFactory() if has_seller else None
        old = StorageFactory(is_short_term_harvest_storage=True)
        self._add(article, "purchase", 3, seller)
        new = self._make_another_storage_short_term(old)

        self._add(article, "purchase", 5, seller)

        expected = sorted([(old.pk, 3), (new.pk, 5)])
        assert self._rows_and_movements(article, "purchase") == (expected, expected)

    def test_a_second_amount_in_one_storage_replaces_the_first(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)

        self._add(article, "harvest", 3)
        self._add(article, "harvest", 5)

        assert self._rows_and_movements(article, "harvest") == (
            [(storage.pk, 0), (storage.pk, 5)],
            [(storage.pk, 5)],
        )


# ---------------------------------------------------------------------------
# The note a list save sends
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestNoteOfAListSave:
    """The lists show the slot's first note and send it with every save. The
    office's text goes to all plans of the slot; an order line's stays there."""

    ORDER_NOTE = "bei Huber abgeben"

    def _slot(self):
        article = ShareArticleFactory()
        line = OrderContentFactory(share_article=article, note=self.ORDER_NOTE)
        harvest = HarvestFactory(share_article=article)
        order_row = TheoreticalHarvestFactory(
            share_article=article,
            share_content=None,
            order_content=line,
            note=self.ORDER_NOTE,
        )
        other_rows = [
            TheoreticalHarvestFactory(
                share_article=article, share_content=None, note="Beet 3"
            ),
            AdditionalTheoreticalHarvestFactory(share_article=article, note="Beet 3"),
        ]
        return harvest, order_row, other_rows

    @staticmethod
    def _notes(rows):
        for row in rows:
            row.refresh_from_db()
        return {row.note for row in rows}

    def test_an_order_lines_note_leaves_the_other_rows_alone(self, tenant):
        harvest, order_row, other_rows = self._slot()

        DocumentationSummaryService.update_additional_theoretical_amount(
            {"note": self.ORDER_NOTE}, harvest.pk, "harvest"
        )

        assert self._notes([order_row]) == {self.ORDER_NOTE}
        assert self._notes(other_rows) == {"Beet 3"}

    def test_an_order_lines_text_typed_over_the_offices_note_is_stored(self, tenant):
        """The list shows the office's note, so whoever sends the line's text
        typed it."""
        from apps.commissioning.models import TheoreticalHarvest

        harvest, order_row, other_rows = self._slot()
        TheoreticalHarvest.objects.filter(pk=order_row.pk).update(note="Beet 3")

        DocumentationSummaryService.update_additional_theoretical_amount(
            {"note": self.ORDER_NOTE}, harvest.pk, "harvest"
        )

        assert self._notes([order_row, *other_rows]) == {self.ORDER_NOTE}

    @pytest.mark.parametrize("note", ["Beet 4", ""], ids=["new-text", "emptied"])
    def test_the_offices_note_goes_to_every_row(self, tenant, note):
        harvest, order_row, other_rows = self._slot()

        DocumentationSummaryService.update_additional_theoretical_amount(
            {"note": note}, harvest.pk, "harvest"
        )

        assert self._notes([order_row, *other_rows]) == {note}

    def test_a_new_additional_amount_does_not_take_an_order_lines_note(self, tenant):
        from apps.commissioning.models import AdditionalTheoreticalHarvest

        article = ShareArticleFactory()
        line = OrderContentFactory(share_article=article, note=self.ORDER_NOTE)
        TheoreticalHarvestFactory(
            share_article=article,
            share_content=None,
            order_content=line,
            note=self.ORDER_NOTE,
        )

        DocumentationSummaryService.add_additional_theoretical_amount(
            {
                "year": 2026,
                "delivery_week": 15,
                "day_number": 1,
                "share_article": article.pk,
                "unit": "KG",
                "size": "M",
                "amount_share_content": 3,
                "amount_order_content": 0,
                "note": self.ORDER_NOTE,
            },
            "harvest",
        )

        added = AdditionalTheoreticalHarvest.objects.filter(share_article=article)
        assert added.exists()
        assert not added.filter(note=self.ORDER_NOTE).exists()


# ---------------------------------------------------------------------------
# _get_theoretical_stock_map with NO day_number (whole-week summary)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestTheoreticalStockMapWithoutDayNumber:
    """``day_number`` is optional — omitting it asks for the WHOLE delivery week
    (``_build_base_filter`` only constrains the day when one is given).

    The missing day must not reach ``StockService.get_theoretical_current_stock``:
    it immediately calls ``int(day_number)``, so the request would die with a
    TypeError (HTTP 500).

    NB every other test in this file MOCKS ``_get_theoretical_stock_map``; these
    call the real thing.
    """

    def test_week_summary_without_day_number_does_not_crash(self, tenant):
        from apps.commissioning.models import Harvest

        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        HarvestFactory(
            year=2026,
            delivery_week=20,
            day_number=1,
            share_article=article,
            amount=Decimal("10"),
            storage=storage,
        )

        result = DocumentationSummaryService._get_theoretical_stock_map(
            "harvest", 2026, 20, None, None, Harvest.objects
        )

        assert isinstance(result, dict)

    def test_baseline_is_the_close_of_the_day_before_the_week(self, tenant):
        """A day's list reads the stock of the day before; the whole week's reads
        it before the Monday, so the baseline is the Sunday before the delivery
        week — not None, and not inside the week."""
        from apps.commissioning.models import Harvest

        with patch.object(
            StockService, "get_theoretical_current_stock", return_value={}
        ) as spy:
            DocumentationSummaryService._get_theoretical_stock_map(
                "harvest", 2026, 20, None, None, Harvest.objects
            )

        kwargs = spy.call_args.kwargs
        assert kwargs["day_number"] == 6, "Sunday (0=Mon..6=Sun)"
        assert kwargs["delivery_week"] == 19, "the week before delivery_week 20"
