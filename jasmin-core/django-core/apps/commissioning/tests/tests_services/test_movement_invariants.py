"""Movement-logic invariants: the correction gate, wash/clean placeholder
storage, the day-scoped theoretical sum, per-day INVENTORY uniqueness, and
future-inventory cascades that must preserve un-counted rows.

These are tested at the mechanism level (the gate, the day-scoped
theoretical sum, the DB constraint) rather than through the full theoretical →
actual → balance chain, whose fixtures (harvest_size, RequiresShortTermStorage,
date derivation) make an end-to-end assertion brittle.
"""

from __future__ import annotations

import datetime as _dt
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.commissioning.models import (
    CleanAmount,
    Harvest,
    MovementShareArticle,
    TheoreticalHarvest,
    WashAmount,
)
from apps.commissioning.services.documentation_service import (
    GenericDocumentationService,
)
from apps.commissioning.services.snapshot_service import SnapshotService
from apps.commissioning.services.theoretical_objects import (
    TheoreticalSourceData,
    create_theoretical_objects,
    recalculate_actual_corrections,
)
from apps.commissioning.tests.factories import (
    HarvestFactory,
    ShareArticleFactory,
    ShareContentFactory,
    StorageFactory,
)
from apps.commissioning.utils.iso_week_utils import make_noon_datetime


def _theoretical_harvest_movement(article, storage, *, amount, day, size="M"):
    """Create a theoretical HARVEST movement (and its TheoreticalHarvest) at the
    same noon datetime an actual correction for that (year, week, day) would use."""
    th = TheoreticalHarvest.objects.create(
        year=2026,
        delivery_week=15,
        day_number=day,
        share_article=article,
        unit="KG",
        size=size,
        storage=storage,
        amount=Decimal(amount),
    )
    return MovementShareArticle.objects.create(
        movement_type="HARVEST",
        is_theoretical=True,
        theoretical_harvest=th,
        share_article=article,
        unit="KG",
        size=size,
        storage=storage,
        amount=Decimal(amount),
        date=make_noon_datetime(2026, 15, day),
    )


@pytest.mark.django_db
class TestCorrectionGateCarriesTheoreticals:
    def test_gate_includes_long_term_harvest_storage(self, tenant):
        """The correction gate must fire for BOTH short- AND long-term
        harvest storage (a comes_from_long_term line plans its harvest on the
        long-term storage), else the actual double-counts the theoretical."""
        short_term = StorageFactory(is_short_term_harvest_storage=True)
        long_term = StorageFactory(
            is_short_term_harvest_storage=False, is_long_term_harvest_storage=True
        )
        other = StorageFactory(
            is_short_term_harvest_storage=False, is_long_term_harvest_storage=False
        )
        carries = GenericDocumentationService._carries_theoreticals

        assert carries(Harvest(storage=short_term)) is True
        assert carries(Harvest(storage=long_term)) is True
        assert carries(Harvest(storage=other)) is False


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_before_the_planned_weeks")
class TestWashCleanPlaceholderStorage:
    def test_placeholders_land_on_short_term_for_long_term_line(self, tenant):
        """The wash/clean ACTUAL placeholders for a long-term line must
        share their theoretical's SHORT-term storage, not the long-term one."""
        article = ShareArticleFactory()
        short_term = StorageFactory(is_short_term_harvest_storage=True)
        long_term = StorageFactory(
            is_short_term_harvest_storage=False, is_long_term_harvest_storage=True
        )
        sc = ShareContentFactory(share_article=article)

        src = TheoreticalSourceData(
            year=2026,
            delivery_week=15,
            delivery_day=2,
            harvesting_day=1,
            washing_day=1,
            cleaning_day=1,
            share_article=article,
            amount=Decimal("10.000"),
            unit="KG",
            size="M",
            note=None,
            washing=True,
            cleaning=True,
            forecast=None,
            is_purchased=False,
            share_content=sc,
            storage=long_term,
            comes_from_long_term_storage=True,
            total_amount_for_shares=Decimal("10.000"),
        )
        create_theoretical_objects([src], create_placeholders=True)

        assert WashAmount.objects.get(share_article=article).storage_id == short_term.id
        assert (
            CleanAmount.objects.get(share_article=article).storage_id == short_term.id
        )


@pytest.mark.django_db
class TestDayScopedTheoreticalSum:
    def test_sum_nets_only_the_corrections_own_day(self, tenant):
        """_sum_theoretical must net only the theoretical(s) for the
        correction's OWN harvesting day. A cumulative date<= would sum every
        earlier day's plan too, so a later correction would subtract an
        already-consumed theoretical (total too low + negative HARVEST rows)."""
        article = ShareArticleFactory()
        short_term = StorageFactory(is_short_term_harvest_storage=True)

        _theoretical_harvest_movement(article, short_term, amount="30", day=1)
        _theoretical_harvest_movement(article, short_term, amount="20", day=3)

        day3 = make_noon_datetime(2026, 15, 3)
        with transaction.atomic():  # _sum_theoretical takes an advisory xact lock
            total = GenericDocumentationService._sum_theoretical(
                share_article_id=str(article.id),
                unit="KG",
                size="M",
                storage_id=str(short_term.id),
                movement_type="HARVEST",
                up_to=day3,
            )
        # Only day 3's theoretical (20) — NOT day1 + day3 (50).
        assert total == Decimal("20")

        day1 = make_noon_datetime(2026, 15, 1)
        with transaction.atomic():
            total_day1 = GenericDocumentationService._sum_theoretical(
                share_article_id=str(article.id),
                unit="KG",
                size="M",
                storage_id=str(short_term.id),
                movement_type="HARVEST",
                up_to=day1,
            )
        assert total_day1 == Decimal("30")


def _harvest_correction(article, storage, *, counted, amount, day):
    """An entered harvest's correction movement on that day of week 15, carrying
    ``amount``."""
    harvest = HarvestFactory(
        share_article=article, storage=storage, day_number=day, amount=Decimal(counted)
    )
    return MovementShareArticle.objects.create(
        movement_type="HARVEST",
        is_theoretical=False,
        harvest=harvest,
        share_article=article,
        unit="KG",
        size="M",
        storage=storage,
        counted_amount=Decimal(counted),
        amount=Decimal(amount),
        date=make_noon_datetime(2026, 15, day),
    )


def _reads_of_a_renet(reference_movements):
    """The SELECTs one re-net runs, without its locks. Its savepoint and the
    search path a tenant connection sets around it are no reads."""
    with (
        patch("core.db_locks.acquire_advisory_xact_lock"),
        CaptureQueriesContext(connection) as captured,
    ):
        recalculate_actual_corrections(reference_movements, collect_movements=[])
    return [
        query["sql"]
        for query in captured.captured_queries
        if query["sql"].startswith("SELECT")
    ]


@pytest.mark.django_db
class TestRenetIsBoundedToTheReferenceDays:
    def test_a_day_whose_theoretical_was_deleted_is_renetted(self, tenant):
        """A correction takes back the whole count once its day's plan is gone."""
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        old_movement = _theoretical_harvest_movement(
            article, storage, amount="30", day=1
        )
        correction = _harvest_correction(
            article, storage, counted="40", amount="10", day=1
        )
        old_movement.theoretical_harvest.delete()
        assert not MovementShareArticle.objects.filter(pk=old_movement.pk).exists()

        recalculate_actual_corrections([old_movement], collect_movements=[])

        correction.refresh_from_db()
        assert correction.amount == Decimal("40")

    def test_a_correction_of_another_day_is_left_alone(self, tenant):
        """A reference movement reaches only the corrections of its own day."""
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        tuesday_plan = _theoretical_harvest_movement(
            article, storage, amount="30", day=1
        )
        thursday = _harvest_correction(
            article, storage, counted="40", amount="7", day=3
        )

        recalculate_actual_corrections([tuesday_plan], collect_movements=[])

        thursday.refresh_from_db()
        assert thursday.amount == Decimal("7")

    def test_reads_do_not_grow_with_the_dimensions(self, tenant):
        """Corrections and theoreticals are each read once for all dimensions."""
        storage = StorageFactory(is_short_term_harvest_storage=True)
        references = []
        for _ in range(3):
            article = ShareArticleFactory()
            references.append(
                _theoretical_harvest_movement(article, storage, amount="30", day=1)
            )
            _harvest_correction(article, storage, counted="40", amount="10", day=1)

        assert len(_reads_of_a_renet(references)) == 2

    def test_without_corrections_the_theoreticals_are_not_read(self, tenant):
        storage = StorageFactory(is_short_term_harvest_storage=True)
        references = [
            _theoretical_harvest_movement(
                ShareArticleFactory(), storage, amount="30", day=1
            )
            for _ in range(3)
        ]

        assert len(_reads_of_a_renet(references)) == 1


@pytest.mark.django_db
class TestInventoryUniquenessPerDay:
    def test_duplicate_inventory_per_entity_day_rejected_at_db(self, tenant):
        """The DB constraint rejects a second INVENTORY for the same
        (entity, day). bulk_create bypasses full_clean so this exercises the
        actual DB-level guard (the concurrency backstop), not just validation."""
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        dt = timezone.make_aware(_dt.datetime(2026, 4, 8, 23, 0, 0))

        MovementShareArticle.objects.create(
            movement_type="INVENTORY",
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
            date=dt,
            amount=Decimal("5"),
            counted_amount=Decimal("5"),
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            MovementShareArticle.objects.bulk_create(
                [
                    MovementShareArticle(
                        movement_type="INVENTORY",
                        share_article=article,
                        unit="KG",
                        size="M",
                        storage=storage,
                        date=dt,
                        amount=Decimal("3"),
                        counted_amount=Decimal("3"),
                    )
                ]
            )


@pytest.mark.django_db
class TestCascadePreservesNullCounted:
    def test_null_counted_inventory_delta_is_preserved(self, tenant):
        """cascade_future_inventories must NOT zero a future INVENTORY it
        can't recompute (counted_amount is NULL) — that would leave it at amount=0 forever.
        """
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        dt = timezone.make_aware(_dt.datetime(2026, 4, 8, 23, 0, 0))

        inv = MovementShareArticle.objects.create(
            movement_type="INVENTORY",
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
            date=dt,
            amount=Decimal("5"),
            counted_amount=None,
        )

        SnapshotService.cascade_future_inventories(
            str(article.id),
            "KG",
            "M",
            str(storage.id),
            after_date=dt - _dt.timedelta(days=1),
        )

        inv.refresh_from_db()
        assert inv.amount == Decimal("5")  # preserved, not zeroed
