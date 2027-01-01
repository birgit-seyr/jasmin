"""Tests for StockService.get_theoretical_current_stock and
StockService.get_current_stock_without_projection."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils.timezone import make_aware
from isoweek import Week

from apps.commissioning.services.stock_service import StockService
from apps.commissioning.tests.factories import (
    MovementShareArticleFactory,
    ShareArticleFactory,
    StockSnapshotFactory,
    StorageFactory,
)


def _dt(year, week, day_index, hour=12):
    """Build an aware datetime from ISO year/week/day."""
    w = Week(year, week)
    attrs = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )
    d = getattr(w, attrs[day_index])()
    return make_aware(datetime.combine(d, time(hour, 0)))


@pytest.mark.django_db
class TestGetTheoreticalCurrentStock:
    def test_empty_returns_empty(self, tenant):
        result = StockService.get_theoretical_current_stock(2026, 15, 2)
        assert result == {}

    def test_single_movement(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            amount=Decimal("25"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 1),  # Tuesday
        )

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        key = (str(article.pk), "KG", "M", str(storage.pk))
        assert key in result
        assert result[key]["theoretical_current_stock"] == 25.0

    def test_snapshot_baseline_plus_movements(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)

        # Snapshot with baseline 100 at start of week
        snap_dt = _dt(2026, 15, 0, hour=6)
        StockSnapshotFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            balance=Decimal("100"),
            snapshot_date=snap_dt,
        )

        # Movement AFTER snapshot: +30
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            amount=Decimal("30"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 1),
        )

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        key = (str(article.pk), "KG", "M", str(storage.pk))
        assert key in result
        # baseline 100 + movement 30 = 130
        assert result[key]["theoretical_current_stock"] == 130.0

    def test_movements_before_snapshot_are_ignored(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)

        snap_dt = _dt(2026, 15, 1, hour=12)
        StockSnapshotFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            balance=Decimal("50"),
            snapshot_date=snap_dt,
        )

        # Movement BEFORE snapshot — should be ignored
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            amount=Decimal("999"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 0, hour=6),
        )

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        key = (str(article.pk), "KG", "M", str(storage.pk))
        # Only the snapshot baseline, old movement excluded
        assert result[key]["theoretical_current_stock"] == 50.0

    def test_inventory_movement_separated(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)

        # Non-inventory movement: +20 (use INVENTORY to avoid source FK requirement)
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            amount=Decimal("20"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 1),
        )

        # INVENTORY movement on target day: +5 delta, a REAL count of 25
        # (counted_amount set — the "this is a count" signal the read path and
        # the snapshot cascade both key on).
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            amount=Decimal("5"),
            counted_amount=Decimal("25"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 2),
        )

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        key = (str(article.pk), "KG", "M", str(storage.pk))
        # theoretical = running_balance - inventory_delta = (20+5) - 5 = 20
        assert result[key]["theoretical_current_stock"] == 20.0
        # counted = running_balance = 25
        assert result[key]["current_stock_amount"] == 25.0

    def test_respects_storage_filter(self, tenant):
        article = ShareArticleFactory()
        s1 = StorageFactory(is_short_term_harvest_storage=True)
        s2 = StorageFactory()

        MovementShareArticleFactory(
            share_article=article,
            storage=s1,
            unit="KG",
            size="M",
            amount=Decimal("10"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 1),
        )
        MovementShareArticleFactory(
            share_article=article,
            storage=s2,
            unit="KG",
            size="M",
            amount=Decimal("30"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 1),
        )

        result = StockService.get_theoretical_current_stock(
            2026,
            15,
            2,
            storage=str(s1.pk),
        )

        assert len(result) == 1
        key = (str(article.pk), "KG", "M", str(s1.pk))
        assert result[key]["theoretical_current_stock"] == 10.0

    def test_metadata_only_inventory_reads_as_uncounted(self, tenant):
        """Read side: a metadata-only INVENTORY row
        (counted_amount IS NULL — flags toggled, no count) reads as UNcounted
        (current_stock_amount=None), NOT a phantom count equal to theoretical.
        The flag stays visible; is_finalized reflects the row (False here)."""
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        # Balance seed (+50) on an earlier day — feeds the running balance but is
        # not part of the target day's inventory map.
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            amount=Decimal("50"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 0),
        )
        # Metadata-only row ON the target day: zero delta, no count, washed=True.
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            amount=Decimal("0"),
            counted_amount=None,
            washed=True,
            movement_type="INVENTORY",
            date=_dt(2026, 15, 2),
        )

        result = StockService.get_theoretical_current_stock(2026, 15, 2)
        key = (str(article.pk), "KG", "M", str(storage.pk))
        assert result[key]["theoretical_current_stock"] == 50.0
        assert result[key]["current_stock_amount"] is None  # NOT a phantom 50
        assert result[key]["washed"] is True
        assert result[key]["is_finalized"] is False


@pytest.mark.django_db
class TestGetTheoreticalCurrentStockFastPath:
    """When target_date == today, the service reads from CurrentStockBalance
    instead of summing the full movement ledger."""

    def test_reads_from_projection_for_today(self, tenant):
        import time_machine

        from apps.commissioning.tests.factories import CurrentStockBalanceFactory

        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)

        # Freeze time to a known day, then create the projection row for it
        with time_machine.travel(_dt(2026, 20, 1, hour=10), tick=False):
            # Seed a maintained balance directly — no movement on this day yet
            CurrentStockBalanceFactory(
                share_article=article,
                storage=storage,
                unit="KG",
                size="M",
                balance=Decimal("42.000"),
            )
            # Insert an UNRELATED movement on a PAST date — the slow path would
            # see it, the fast path should not (it reads the projection)
            MovementShareArticleFactory(
                share_article=article,
                storage=storage,
                unit="KG",
                size="M",
                amount=Decimal("999"),
                movement_type="INVENTORY",
                date=_dt(2026, 15, 1),
            )

            # day_number=1 (Tuesday of week 20) == today
            result = StockService.get_theoretical_current_stock(2026, 20, 1)

            key = (str(article.pk), "KG", "M", str(storage.pk))
            # Fast path returned the projection value (42), not the legacy
            # sum-of-movements which would be 999
            assert result[key]["theoretical_current_stock"] == 42.0
            assert result[key]["current_stock_amount"] is None  # no INV today

    def test_today_inventory_delta_subtracted_from_theoretical(self, tenant):
        import time_machine

        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)

        with time_machine.travel(_dt(2026, 20, 1, hour=10), tick=False):
            from apps.commissioning.tests.factories import (
                CurrentStockBalanceFactory,
            )

            CurrentStockBalanceFactory(
                share_article=article,
                storage=storage,
                unit="KG",
                size="M",
                balance=Decimal("30.000"),  # post-correction current balance
            )
            # Today's INVENTORY with a +5 correction → theoretical (pre-corr) is 25.
            # A REAL count of 30 (counted_amount set — the "this is a count" signal).
            MovementShareArticleFactory(
                share_article=article,
                storage=storage,
                unit="KG",
                size="M",
                amount=Decimal("5"),
                counted_amount=Decimal("30"),
                movement_type="INVENTORY",
                date=_dt(2026, 20, 1, hour=8),
            )

            result = StockService.get_theoretical_current_stock(2026, 20, 1)

            key = (str(article.pk), "KG", "M", str(storage.pk))
            assert result[key]["theoretical_current_stock"] == 25.0
            assert result[key]["current_stock_amount"] == 30.0


@pytest.mark.django_db
class TestGetCurrentStockWithoutProjection:
    """A day's stock from the snapshots and the movements after them, past a
    lagging ``CurrentStockBalance`` projection — and past an inventory whose
    correction delta still answers an earlier balance. The stock comes from
    inventory counts, the movements that need no source."""

    def test_reads_past_a_lagging_projection(self, tenant):
        import time_machine

        from apps.commissioning.tests.factories import CurrentStockBalanceFactory

        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)

        with time_machine.travel(_dt(2026, 20, 1, hour=10), tick=False):
            # The projection still counts 42; the ledger holds last week's
            # count of 20 and today's count of 25 (a +5 correction).
            CurrentStockBalanceFactory(
                share_article=article,
                storage=storage,
                unit="KG",
                size="M",
                balance=Decimal("42.000"),
            )
            MovementShareArticleFactory(
                share_article=article,
                storage=storage,
                amount=Decimal("20"),
                counted_amount=Decimal("20"),
                movement_type="INVENTORY",
                date=_dt(2026, 19, 1),
            )
            MovementShareArticleFactory(
                share_article=article,
                storage=storage,
                amount=Decimal("5"),
                counted_amount=Decimal("25"),
                movement_type="INVENTORY",
                date=_dt(2026, 20, 1, hour=8),
            )

            result = StockService.get_current_stock_without_projection(2026, 20, 1)

        key = (str(article.pk), "KG", "M", str(storage.pk))
        assert result[key]["theoretical_current_stock"] == 20.0
        assert result[key]["current_stock_amount"] == 25.0

    def test_a_counts_snapshot_holds_while_its_correction_is_stale(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory()
        # Counted 5 at 18:00; the snapshot holds the count, while the
        # inventory's delta (+9) still answers a balance that has since changed.
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            amount=Decimal("9"),
            counted_amount=Decimal("5"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 1, hour=18),
        )
        StockSnapshotFactory(
            share_article=article,
            storage=storage,
            unit="KG",
            size="M",
            balance=Decimal("5"),
            snapshot_date=_dt(2026, 15, 1, hour=18),
        )

        result = StockService.get_current_stock_without_projection(2026, 15, 1)

        key = (str(article.pk), "KG", "M", str(storage.pk))
        assert result[key]["current_stock_amount"] == 5.0

    def test_leaves_out_the_movements_after_the_day(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory()
        # Counted 8 on Monday and 5 on Wednesday; Tuesday has no count.
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            amount=Decimal("8"),
            counted_amount=Decimal("8"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 0),
        )
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            amount=Decimal("-3"),
            counted_amount=Decimal("5"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 2),
        )

        result = StockService.get_current_stock_without_projection(2026, 15, 1)

        key = (str(article.pk), "KG", "M", str(storage.pk))
        assert result[key]["theoretical_current_stock"] == 8.0
        assert result[key]["current_stock_amount"] is None

    def test_reads_only_the_articles_asked_for(self, tenant):
        wanted = ShareArticleFactory()
        other = ShareArticleFactory()
        storage = StorageFactory()
        for article in (wanted, other):
            MovementShareArticleFactory(
                share_article=article,
                storage=storage,
                movement_type="INVENTORY",
                date=_dt(2026, 15, 0),
            )
            StockSnapshotFactory(
                share_article=article,
                storage=storage,
                unit="KG",
                size="M",
                balance=Decimal("10"),
                snapshot_date=_dt(2026, 15, 0),
            )

        result = StockService.get_current_stock_without_projection(
            2026, 15, 1, entity_filter={"share_article_id": [wanted.pk]}
        )

        # The snapshots are scoped as well as the movements.
        assert {key[0] for key in result} == {str(wanted.pk)}


def _moved(article, storage, amount, date):
    """A movement that is no count: an inventory row without a counted amount
    needs no source."""
    MovementShareArticleFactory(
        share_article=article,
        storage=storage,
        amount=Decimal(amount),
        movement_type="INVENTORY",
        date=date,
    )


def _snapshot(article, storage, balance, date):
    StockSnapshotFactory(
        share_article=article,
        storage=storage,
        balance=Decimal(balance),
        snapshot_date=date,
    )


def _count(article, storage, balance, date):
    """A count whose own correction of 999 would show if it were added again."""
    MovementShareArticleFactory(
        share_article=article,
        storage=storage,
        amount=Decimal("999"),
        counted_amount=Decimal(balance),
        movement_type="INVENTORY",
        date=date,
    )


def _stock_by_storage(result):
    return {
        storage_id: row["theoretical_current_stock"]
        for (_, _, _, storage_id), row in result.items()
    }


@pytest.mark.django_db
class TestMovementsAfterTheKnownBalance:
    """The running balance is the latest snapshot or count plus the movements
    after it. The days read here have no count of their own."""

    @pytest.mark.parametrize("known_balance", [_snapshot, _count])
    def test_a_missing_storage_is_an_entity_of_its_own(self, tenant, known_balance):
        article = ShareArticleFactory()
        known_later, never_known = StorageFactory(), StorageFactory()

        known_balance(article, None, "50", _dt(2026, 15, 0, hour=8))
        _moved(article, None, "100", _dt(2026, 15, 0, hour=10))
        known_balance(article, None, "10", _dt(2026, 15, 0, hour=12))
        _moved(article, None, "4", _dt(2026, 15, 1, hour=12))

        _moved(article, known_later, "7", _dt(2026, 15, 0, hour=8))
        known_balance(article, known_later, "20", _dt(2026, 15, 1, hour=18))

        _moved(article, never_known, "3", _dt(2026, 15, 0, hour=8))

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        assert _stock_by_storage(result) == {
            None: 14.0,
            str(known_later.pk): 20.0,
            str(never_known.pk): 3.0,
        }

    @pytest.mark.parametrize("other", [{"unit": "PCS"}, {"size": "L"}])
    def test_a_balance_covers_only_its_own_unit_and_size(self, tenant, other):
        article, storage = ShareArticleFactory(), StorageFactory()
        MovementShareArticleFactory(
            share_article=article,
            storage=storage,
            amount=Decimal("7"),
            movement_type="INVENTORY",
            date=_dt(2026, 15, 0, hour=8),
            **other,
        )
        _snapshot(article, storage, "50", _dt(2026, 15, 0))
        _count(article, storage, "80", _dt(2026, 15, 1))

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        other_key = (
            str(article.pk),
            other.get("unit", "KG"),
            other.get("size", "M"),
            str(storage.pk),
        )
        assert {
            key: row["theoretical_current_stock"] for key, row in result.items()
        } == {
            (str(article.pk), "KG", "M", str(storage.pk)): 80.0,
            other_key: 7.0,
        }

    def test_a_movement_at_the_snapshots_moment_is_in_it(self, tenant):
        article, storage = ShareArticleFactory(), StorageFactory()
        moment = _dt(2026, 15, 0)
        _moved(article, storage, "30", moment)
        _snapshot(article, storage, "50", moment)
        _moved(article, storage, "1", moment + timedelta(seconds=1))

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        assert _stock_by_storage(result) == {str(storage.pk): 51.0}

    @pytest.mark.parametrize(
        ("snapshot_day", "count_day", "expected"),
        [(0, 2, 81.0), (2, 0, 51.0), (2, 2, 51.0)],
        ids=["count later", "snapshot later", "same moment: the snapshot"],
    )
    def test_the_later_of_snapshot_and_count_holds(
        self, tenant, snapshot_day, count_day, expected
    ):
        article, storage = ShareArticleFactory(), StorageFactory()
        _snapshot(article, storage, "50", _dt(2026, 15, snapshot_day))
        _count(article, storage, "80", _dt(2026, 15, count_day))
        _moved(article, storage, "5", _dt(2026, 15, 1))
        _moved(article, storage, "1", _dt(2026, 15, 2, hour=18))

        result = StockService.get_theoretical_current_stock(2026, 15, 3)

        assert _stock_by_storage(result) == {str(storage.pk): expected}

    def test_a_balance_known_after_the_day_covers_nothing(self, tenant):
        article, storage = ShareArticleFactory(), StorageFactory()
        _moved(article, storage, "5", _dt(2026, 15, 1))
        _snapshot(article, storage, "50", _dt(2026, 15, 3))
        _count(article, storage, "80", _dt(2026, 15, 4))

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        assert _stock_by_storage(result) == {str(storage.pk): 5.0}

    def test_entities_without_a_movement_to_add_stay_in_the_result(self, tenant):
        article = ShareArticleFactory()
        only_zero, only_before, no_movement = (StorageFactory() for _ in range(3))
        _moved(article, only_zero, "0", _dt(2026, 15, 1))
        _moved(article, only_before, "30", _dt(2026, 15, 0, hour=8))
        _snapshot(article, only_before, "0", _dt(2026, 15, 1))
        _snapshot(article, no_movement, "6", _dt(2026, 15, 1))

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        assert _stock_by_storage(result) == {
            str(only_zero.pk): 0.0,
            str(only_before.pk): 0.0,
            str(no_movement.pk): 6.0,
        }

    def test_amounts_add_up_exactly(self, tenant):
        """As floats, three times 0.1 is 0.30000000000000004."""
        article, storage = ShareArticleFactory(), StorageFactory()
        for hour in (8, 9, 10):
            _moved(article, storage, "0.1", _dt(2026, 15, 1, hour=hour))

        result = StockService.get_theoretical_current_stock(2026, 15, 2)

        assert _stock_by_storage(result) == {str(storage.pk): 0.3}

    def test_the_scope_takes_several_articles_and_one_storage(self, tenant):
        tomatoes, carrots, onions = (ShareArticleFactory() for _ in range(3))
        storage, other_storage = StorageFactory(), StorageFactory()
        for article in (tomatoes, carrots, onions):
            for place in (storage, other_storage):
                _moved(article, place, "30", _dt(2026, 15, 0, hour=8))
                _moved(article, place, "2", _dt(2026, 15, 1))
        _snapshot(tomatoes, storage, "10", _dt(2026, 15, 0))
        _count(carrots, storage, "20", _dt(2026, 15, 0))

        result = StockService.get_theoretical_current_stock(
            2026,
            15,
            2,
            storage=str(storage.pk),
            entity_filter={"share_article_id": [tomatoes.pk, carrots.pk]},
        )

        assert {
            key: row["theoretical_current_stock"] for key, row in result.items()
        } == {
            (str(tomatoes.pk), "KG", "M", str(storage.pk)): 12.0,
            (str(carrots.pk), "KG", "M", str(storage.pk)): 22.0,
        }

    def test_the_queries_do_not_grow_with_the_movements(self, tenant):
        article, storage = ShareArticleFactory(), StorageFactory()

        def add_a_day(day):
            _moved(article, storage, "1", _dt(2026, 14, day, hour=8))
            _snapshot(article, storage, "10", _dt(2026, 14, day, hour=10))
            _count(article, storage, "20", _dt(2026, 14, day, hour=12))
            _moved(article, storage, "1", _dt(2026, 14, day, hour=14))

        add_a_day(0)
        with CaptureQueriesContext(connection) as few:
            StockService.get_theoretical_current_stock(2026, 15, 2)
        for day in range(1, 7):
            add_a_day(day)
        with CaptureQueriesContext(connection) as many:
            result = StockService.get_theoretical_current_stock(2026, 15, 2)

        assert len(many) == len(few)
        assert _stock_by_storage(result) == {str(storage.pk): 21.0}
