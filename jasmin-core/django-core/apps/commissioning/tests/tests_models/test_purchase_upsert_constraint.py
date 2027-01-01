"""Purchase no-seller upsert key must be unique at the DB level.

``bulk_set_purchase_as_expected`` and ``_ensure_purchase_placeholder`` upsert
Purchase rows on
``(year, delivery_week, day_number, share_article, unit, size, storage)`` while
leaving ``seller`` NULL. The seller-scoped partial constraint only
fires when ``seller IS NOT NULL``, so concurrent no-seller upserts could
double-insert (MultipleObjectsReturned + double-counted stock). A separate
partial UniqueConstraint (condition ``seller IS NULL``, ``nulls_distinct=
False``) closes that gap, and treats NULLs in the key — a NULL
``day_number`` included — as equal.
"""

from __future__ import annotations

import pytest
from django.db import IntegrityError, transaction

from apps.commissioning.constants import PURCHASE_DAY
from apps.commissioning.models import (
    AdditionalTheoreticalHarvest,
    AdditionalTheoreticalPurchase,
    Purchase,
)
from apps.commissioning.tests.factories import (
    AdditionalTheoreticalHarvestFactory,
    AdditionalTheoreticalPurchaseFactory,
    PurchaseFactory,
    ResellerFactory,
    ShareArticleFactory,
    StorageFactory,
)


@pytest.mark.django_db
class TestPurchaseNoSellerUniqueConstraint:
    def test_duplicate_no_seller_key_raises_integrity_error(self, tenant):
        """Second insert on the same no-seller key is rejected by the DB."""
        article = ShareArticleFactory(is_purchased=True)
        storage = StorageFactory(is_short_term_harvest_storage=True)

        PurchaseFactory(
            year=2026,
            delivery_week=15,
            day_number=1,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
            seller=None,
        )

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                PurchaseFactory(
                    year=2026,
                    delivery_week=15,
                    day_number=1,
                    share_article=article,
                    unit="KG",
                    size="M",
                    storage=storage,
                    seller=None,
                )

    def test_null_day_number_still_dedupes(self, tenant):
        """bulk_set_purchase_as_expected leaves day_number NULL; nulls_distinct
        keeps those rows de-duped too."""
        article = ShareArticleFactory(is_purchased=True)
        storage = StorageFactory(is_short_term_harvest_storage=True)

        PurchaseFactory(
            year=2026,
            delivery_week=21,
            day_number=None,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
            seller=None,
        )

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                PurchaseFactory(
                    year=2026,
                    delivery_week=21,
                    day_number=None,
                    share_article=article,
                    unit="KG",
                    size="M",
                    storage=storage,
                    seller=None,
                )

    def test_seller_scoped_path_unaffected(self, tenant):
        """The no-seller constraint must not block seller-bearing rows: two
        Purchases on the same key but with a non-NULL seller fall under the
        seller-scoped constraint only, and differing sellers stay distinct."""
        article = ShareArticleFactory(is_purchased=True)
        storage = StorageFactory(is_short_term_harvest_storage=True)
        seller_a = ResellerFactory()
        seller_b = ResellerFactory()

        PurchaseFactory(
            year=2026,
            delivery_week=22,
            day_number=1,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
            seller=seller_a,
        )
        # Same composite key, different seller — allowed (no constraint fires).
        PurchaseFactory(
            year=2026,
            delivery_week=22,
            day_number=1,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
            seller=seller_b,
        )

        assert (
            Purchase.objects.filter(
                year=2026, delivery_week=22, day_number=1, share_article=article
            ).count()
            == 2
        )

    def test_seller_row_coexists_with_no_seller_row(self, tenant):
        """A seller row and a no-seller row on the same composite key live under
        two different partial constraints — neither blocks the other."""
        article = ShareArticleFactory(is_purchased=True)
        storage = StorageFactory(is_short_term_harvest_storage=True)
        seller = ResellerFactory()

        PurchaseFactory(
            year=2026,
            delivery_week=23,
            day_number=1,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
            seller=None,
        )
        PurchaseFactory(
            year=2026,
            delivery_week=23,
            day_number=1,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
            seller=seller,
        )

        assert (
            Purchase.objects.filter(
                year=2026, delivery_week=23, day_number=1, share_article=article
            ).count()
            == 2
        )


@pytest.mark.django_db
class TestAdditionalPurchaseNoSellerUniqueConstraint:
    """An additional planned purchase without a supplier is one row per weekly
    slot and storage. ``save()`` validates the constraint itself, so the
    database's own refusal is reached through ``bulk_create``."""

    @staticmethod
    def _slot(article, storage, day_number=PURCHASE_DAY):
        return {
            "year": 2026,
            "delivery_week": 15,
            "day_number": day_number,
            "share_article": article,
            "unit": "KG",
            "size": "M",
            "storage": storage,
            "seller": None,
        }

    @pytest.mark.parametrize("day_number", [PURCHASE_DAY, None])
    def test_a_second_row_without_a_supplier_is_refused(self, tenant, day_number):
        article = ShareArticleFactory(is_purchased=True)
        storage = StorageFactory(is_short_term_harvest_storage=True)
        slot = self._slot(article, storage, day_number)
        AdditionalTheoreticalPurchaseFactory(**slot)

        with pytest.raises(IntegrityError), transaction.atomic():
            AdditionalTheoreticalPurchase.objects.bulk_create(
                [AdditionalTheoreticalPurchase(**slot, amount=3)]
            )

    def test_another_storage_or_a_supplier_keeps_its_own_row(self, tenant):
        article = ShareArticleFactory(is_purchased=True)
        slot = self._slot(article, StorageFactory(is_short_term_harvest_storage=True))
        long_term = StorageFactory(
            is_short_term_harvest_storage=False, is_long_term_harvest_storage=True
        )

        AdditionalTheoreticalPurchaseFactory(**slot)
        AdditionalTheoreticalPurchaseFactory(**{**slot, "storage": long_term})
        AdditionalTheoreticalPurchaseFactory(**{**slot, "seller": ResellerFactory()})

        assert (
            AdditionalTheoreticalPurchase.objects.filter(share_article=article).count()
            == 3
        )


@pytest.mark.django_db
class TestAdditionalAmountUniquePerStorage:
    """An additional planned purchase of one supplier is one row per weekly slot
    and storage, an additional planned harvest one per day, storage and
    destination (shares or orders). The database's own refusal is reached
    through ``bulk_create``, as ``save()`` validates the constraint itself."""

    KEY = {
        "year": 2026,
        "delivery_week": 15,
        "day_number": PURCHASE_DAY,
        "unit": "KG",
        "size": "M",
    }

    @staticmethod
    def _storages():
        return (
            StorageFactory(is_short_term_harvest_storage=True),
            StorageFactory(is_long_term_harvest_storage=True),
        )

    def test_a_suppliers_purchase_keeps_one_row_per_storage(self, tenant):
        short_term, long_term = self._storages()
        slot = {
            **self.KEY,
            "share_article": ShareArticleFactory(is_purchased=True),
            "seller": ResellerFactory(),
        }

        AdditionalTheoreticalPurchaseFactory(**slot, storage=short_term)
        AdditionalTheoreticalPurchaseFactory(**slot, storage=long_term)

        with pytest.raises(IntegrityError), transaction.atomic():
            AdditionalTheoreticalPurchase.objects.bulk_create(
                [AdditionalTheoreticalPurchase(**slot, storage=short_term, amount=3)]
            )
        assert AdditionalTheoreticalPurchase.objects.filter(**slot).count() == 2

    def test_a_harvest_keeps_one_row_per_storage_and_destination(self, tenant):
        short_term, long_term = self._storages()
        slot = {**self.KEY, "share_article": ShareArticleFactory()}

        AdditionalTheoreticalHarvestFactory(
            **slot, storage=short_term, for_share_content=True
        )
        AdditionalTheoreticalHarvestFactory(
            **slot, storage=long_term, for_share_content=True
        )
        AdditionalTheoreticalHarvestFactory(
            **slot, storage=short_term, for_order_content=True
        )

        with pytest.raises(IntegrityError), transaction.atomic():
            AdditionalTheoreticalHarvest.objects.bulk_create(
                [
                    AdditionalTheoreticalHarvest(
                        **slot, storage=short_term, for_share_content=True, amount=3
                    )
                ]
            )
        assert AdditionalTheoreticalHarvest.objects.filter(**slot).count() == 3


@pytest.mark.django_db
class TestPurchaseSellerUniqueConstraint:
    KEY = {
        "year": 2026,
        "delivery_week": 24,
        "day_number": 1,
        "unit": "KG",
        "size": "M",
    }

    def test_one_seller_buys_into_two_storages(self, tenant):
        article = ShareArticleFactory(is_purchased=True)
        seller = ResellerFactory()

        PurchaseFactory(
            **self.KEY, share_article=article, seller=seller, storage=StorageFactory()
        )
        PurchaseFactory(
            **self.KEY, share_article=article, seller=seller, storage=StorageFactory()
        )

        assert Purchase.objects.filter(share_article=article).count() == 2

    def test_a_second_row_of_a_seller_in_one_storage_is_refused(self, tenant):
        article = ShareArticleFactory(is_purchased=True)
        seller = ResellerFactory()
        storage = StorageFactory()
        PurchaseFactory(
            **self.KEY, share_article=article, seller=seller, storage=storage
        )

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                PurchaseFactory(
                    **self.KEY, share_article=article, seller=seller, storage=storage
                )
