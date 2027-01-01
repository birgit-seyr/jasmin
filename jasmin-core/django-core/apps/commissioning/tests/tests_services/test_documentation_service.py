"""Tests for GenericDocumentationService."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.commissioning.constants import PURCHASE_DAY
from apps.commissioning.models import (
    CurrentStockBalance,
    Harvest,
    MovementShareArticle,
    Purchase,
    Waste,
)
from apps.commissioning.services.documentation_service import (
    GenericDocumentationService,
)
from apps.commissioning.tests.factories import (
    HarvestFactory,
    MovementShareArticleFactory,
    OrderContentFactory,
    PurchaseFactory,
    ShareArticleFactory,
    StorageFactory,
    TheoreticalHarvestFactory,
    TheoreticalPurchaseFactory,
)
from apps.commissioning.utils.iso_week_utils import make_noon_datetime


def _harvest_data(*, article=None, storage=None, amount=None, **overrides):
    """Return validated_data dict suitable for Harvest creation."""
    if article is None:
        article = ShareArticleFactory()
    if storage is None:
        storage = StorageFactory(is_short_term_harvest_storage=True)
    data = {
        "year": 2026,
        "delivery_week": 15,
        "day_number": 1,
        "share_article": article,
        "unit": "KG",
        "size": "M",
        "amount": amount,
        "note": "",
        f"storage_{storage.pk}": True,
    }
    data.update(overrides)
    return data


def _purchase_data(*, article=None, storage=None, amount=None, **overrides):
    if article is None:
        article = ShareArticleFactory(is_purchased=True)
    if storage is None:
        storage = StorageFactory(is_short_term_harvest_storage=True)
    data = {
        "year": 2026,
        "delivery_week": 15,
        "share_article": article,
        "unit": "KG",
        "size": "M",
        "amount": amount,
        "note": "",
        f"storage_{storage.pk}": True,
    }
    data.update(overrides)
    return data


def _waste_data(*, article=None, storage=None, amount=Decimal("5"), **overrides):
    if article is None:
        article = ShareArticleFactory()
    if storage is None:
        storage = StorageFactory(is_short_term_harvest_storage=True)
    data = {
        "year": 2026,
        "delivery_week": 15,
        "day_number": 1,
        "share_article": article,
        "storage": storage,
        "unit": "KG",
        "size": "M",
        "amount": amount,
        "note": "",
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# create_with_related_objects
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCreateWithRelatedObjects:
    def test_creates_harvest_and_movement(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        data = _harvest_data(article=article, storage=storage, amount=Decimal("20"))

        instance = GenericDocumentationService.create_with_related_objects(
            Harvest, data
        )

        assert instance.pk is not None
        assert instance.share_article == article
        assert instance.storage == storage
        # A movement should have been created
        assert MovementShareArticle.objects.filter(harvest=instance).exists()

    def test_creates_purchase_and_movement(self, tenant):
        article = ShareArticleFactory(is_purchased=True)
        storage = StorageFactory(is_short_term_harvest_storage=True)
        data = _purchase_data(article=article, storage=storage, amount=Decimal("30"))

        instance = GenericDocumentationService.create_with_related_objects(
            Purchase, data
        )

        assert instance.pk is not None
        assert MovementShareArticle.objects.filter(purchase=instance).exists()

    def test_waste_movement_negates_amount(self, tenant):
        data = _waste_data(amount=Decimal("10"))

        instance = GenericDocumentationService.create_with_related_objects(Waste, data)

        movement = MovementShareArticle.objects.get(waste=instance)
        assert movement.amount == Decimal("-10")

    def test_placeholder_harvest_skips_movement(self, tenant):
        """Harvest on short-term storage with amount=None → no movement."""
        storage = StorageFactory(is_short_term_harvest_storage=True)
        data = _harvest_data(storage=storage, amount=None)

        instance = GenericDocumentationService.create_with_related_objects(
            Harvest, data
        )

        assert instance.pk is not None
        assert not MovementShareArticle.objects.filter(harvest=instance).exists()

    def test_harvest_on_non_short_term_storage(self, tenant):
        """Regular storage → amount used directly, no correction mode."""
        storage = StorageFactory(is_short_term_harvest_storage=False)
        data = _harvest_data(storage=storage, amount=Decimal("15"))

        instance = GenericDocumentationService.create_with_related_objects(
            Harvest, data
        )

        movement = MovementShareArticle.objects.get(harvest=instance)
        assert movement.amount == Decimal("15")
        assert movement.counted_amount is None


# ---------------------------------------------------------------------------
# update_with_related_objects
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestUpdateWithRelatedObjects:
    def test_updates_fields_and_recreates_movement(self, tenant):
        """Updating amount should delete old movement and create a new one."""
        storage = StorageFactory(is_short_term_harvest_storage=False)
        data = _harvest_data(storage=storage, amount=Decimal("10"))
        instance = GenericDocumentationService.create_with_related_objects(
            Harvest, data
        )
        old_movement_id = MovementShareArticle.objects.get(harvest=instance).pk

        update_data = {"amount": Decimal("25")}
        GenericDocumentationService.update_with_related_objects(instance, update_data)

        instance.refresh_from_db()
        assert instance.amount == Decimal("25")
        new_movement = MovementShareArticle.objects.get(harvest=instance)
        assert new_movement.pk != old_movement_id
        assert new_movement.amount == Decimal("25")

    def test_waste_update_negates(self, tenant):
        data = _waste_data(amount=Decimal("5"))
        instance = GenericDocumentationService.create_with_related_objects(Waste, data)

        GenericDocumentationService.update_with_related_objects(
            instance, {"amount": Decimal("8")}
        )

        movement = MovementShareArticle.objects.get(waste=instance)
        assert movement.amount == Decimal("-8")


@pytest.mark.django_db
class TestStorageChange:
    """A documented row that moves to another storage takes its stock along."""

    @staticmethod
    def _balances(article):
        return dict(
            CurrentStockBalance.objects.filter(share_article=article).values_list(
                "storage_id", "balance"
            )
        )

    def test_the_old_storage_falls_back_to_its_plan(self, tenant):
        article = ShareArticleFactory()
        old = StorageFactory(is_short_term_harvest_storage=True)
        new = StorageFactory()
        MovementShareArticleFactory(
            theoretical_harvest=TheoreticalHarvestFactory(
                share_article=article, share_content=None, storage=old
            ),
            date=make_noon_datetime(2026, 15, 1),
            share_article=article,
            amount=Decimal("30"),
            is_theoretical=True,
            storage=old,
        )
        harvest = GenericDocumentationService.create_with_related_objects(
            Harvest, _harvest_data(article=article, storage=old, amount=Decimal("50"))
        )
        assert self._balances(article) == {old.pk: Decimal("50")}

        GenericDocumentationService.update_with_related_objects(
            harvest, {f"storage_{new.pk}": True}
        )

        assert self._balances(article) == {
            old.pk: Decimal("30"),
            new.pk: Decimal("50"),
        }

    def test_a_placeholder_without_an_amount_moves_no_stock(self, tenant):
        article = ShareArticleFactory()
        long_term = StorageFactory(is_long_term_harvest_storage=True)
        placeholder = HarvestFactory(share_article=article, amount=None)

        GenericDocumentationService.update_with_related_objects(
            placeholder, {f"storage_{long_term.pk}": True}
        )

        placeholder.refresh_from_db()
        assert placeholder.storage_id == long_term.pk
        assert not MovementShareArticle.objects.filter(share_article=article).exists()

    def test_waste_leaves_the_old_storage_without_a_balance(self, tenant):
        article = ShareArticleFactory()
        new = StorageFactory()
        waste = GenericDocumentationService.create_with_related_objects(
            Waste, _waste_data(article=article, amount=Decimal("5"))
        )

        GenericDocumentationService.update_with_related_objects(
            waste, {f"storage_{new.pk}": True}
        )

        assert self._balances(article) == {new.pk: Decimal("-5")}


# ---------------------------------------------------------------------------
# The note of an order line
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestOrderLineNote:
    """The pages show an order line's note in the row and send it back with
    every save. The row and its movement take only the office's own text."""

    ORDER_NOTE = "bei Huber abgeben"

    def _plan_an_order_line(self, factory, article):
        line = OrderContentFactory(share_article=article, note=self.ORDER_NOTE)
        factory(
            share_article=article,
            day_number=PURCHASE_DAY,
            share_content=None,
            order_content=line,
            note=self.ORDER_NOTE,
        )

    @pytest.mark.parametrize(
        ("note", "stored"),
        [(ORDER_NOTE, None), ("zwei Kisten matschig", "zwei Kisten matschig")],
        ids=["order-note", "own-text"],
    )
    @pytest.mark.parametrize(
        "kind",
        [
            (Harvest, _harvest_data, TheoreticalHarvestFactory, "harvest"),
            (Purchase, _purchase_data, TheoreticalPurchaseFactory, "purchase"),
        ],
        ids=["harvest", "purchase"],
    )
    def test_a_new_row_stores_only_the_offices_text(self, tenant, kind, note, stored):
        model, values, planned_factory, source = kind
        article = ShareArticleFactory(is_purchased=True)
        self._plan_an_order_line(planned_factory, article)

        instance = GenericDocumentationService.create_with_related_objects(
            model,
            values(
                article=article,
                amount=Decimal("5"),
                day_number=PURCHASE_DAY,
                note=note,
            ),
        )

        instance.refresh_from_db()
        assert instance.note == stored
        assert MovementShareArticle.objects.get(**{source: instance}).note == stored

    @pytest.mark.parametrize(
        ("factory", "planned_factory", "source"),
        [
            (HarvestFactory, TheoreticalHarvestFactory, "harvest"),
            (PurchaseFactory, TheoreticalPurchaseFactory, "purchase"),
        ],
        ids=["harvest", "purchase"],
    )
    def test_an_edit_that_sends_no_slot_leaves_the_order_note_out(
        self, tenant, factory, planned_factory, source
    ):
        article = ShareArticleFactory(is_purchased=True)
        self._plan_an_order_line(planned_factory, article)
        row = factory(
            share_article=article, day_number=PURCHASE_DAY, amount=Decimal("5")
        )

        GenericDocumentationService.update_with_related_objects(
            row, {"amount": Decimal("6"), "note": self.ORDER_NOTE}
        )

        row.refresh_from_db()
        assert (row.amount, row.note) == (Decimal("6"), None)
        assert MovementShareArticle.objects.get(**{source: row}).note is None

    def test_the_same_text_without_an_order_line_is_the_offices(self, tenant):
        article = ShareArticleFactory()
        TheoreticalHarvestFactory(
            share_article=article, share_content=None, note=self.ORDER_NOTE
        )

        harvest = GenericDocumentationService.create_with_related_objects(
            Harvest,
            _harvest_data(article=article, amount=Decimal("5"), note=self.ORDER_NOTE),
        )

        harvest.refresh_from_db()
        assert harvest.note == self.ORDER_NOTE


# ---------------------------------------------------------------------------
# Correction mode (short-term storage)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCorrectionMode:
    def test_correction_subtracts_theoretical_sum(self, tenant):
        """On short-term storage, movement.amount = counted_amount − Σ theoretical."""
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)

        # Create a theoretical movement for the same dimension.
        # Use a separate Harvest (day=2) to avoid unique_together conflict
        # with the actual Harvest (day=1) created below.
        import datetime as _dt

        from django.utils import timezone as _tz
        from isoweek import Week

        week = Week(2026, 15)
        movement_date = _tz.make_aware(
            _dt.datetime.combine(week.tuesday(), _dt.time(12, 0, 0))
        )

        theoretical_harvest = HarvestFactory(
            share_article=article,
            storage=storage,
            amount=Decimal("30"),
            year=2026,
            delivery_week=15,
            day_number=2,
        )
        MovementShareArticle.objects.create(
            date=movement_date,
            movement_type="HARVEST",
            share_article=article,
            amount=Decimal("30"),
            unit="KG",
            size="M",
            storage=storage,
            is_theoretical=True,
            harvest=theoretical_harvest,
        )

        # Now create the actual Harvest with counted amount = 50
        data = _harvest_data(
            article=article,
            storage=storage,
            amount=Decimal("50"),
        )
        instance = GenericDocumentationService.create_with_related_objects(
            Harvest, data
        )

        movement = MovementShareArticle.objects.get(harvest=instance)
        # amount = counted(50) − theoretical_sum(30) = 20
        assert movement.counted_amount == Decimal("50")
        assert movement.amount == Decimal("20")
