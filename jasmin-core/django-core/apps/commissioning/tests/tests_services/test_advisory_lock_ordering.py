"""Advisory locks for multi-entity stock operations must be acquired in
one canonical (sorted) order.

The ``current_balance:*`` lock is transaction-scoped and held to the outer
commit, so two concurrent operations over an overlapping entity set deadlock
(AB/BA) unless every acquirer takes the shared locks in the same order. These
tests pin that ordering at the chokepoints:

* ``CurrentBalanceService.acquire_locks_for_entities`` — the up-front pre-acquire
  used by the bulk stock views.
* ``SnapshotService.cascade_for_movements`` — the backstop for every list-cascade
  caller (recompute, documentation, ...).
* ``GenericDocumentationService.lock_stock`` — the up-front locks of documented
  harvests and purchases, the ``theoretical_sum:*`` ones first.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.commissioning.models import Harvest
from apps.commissioning.services.current_balance_service import CurrentBalanceService
from apps.commissioning.services.documentation_service import (
    GenericDocumentationService,
)
from apps.commissioning.services.documentation_summary_service import (
    DocumentationSummaryService,
)
from apps.commissioning.services.inventory_counts import get_or_create_inventory
from apps.commissioning.services.snapshot_service import SnapshotService
from apps.commissioning.services.theoretical_objects import (
    recalculate_actual_corrections,
)
from apps.commissioning.tests.factories import ShareArticleFactory, StorageFactory


def test_acquire_locks_for_entities_sorted_and_deduped():
    entity_keys = [
        ("art2", "KG", "M", "s1"),
        ("art1", "KG", "M", "s1"),
        ("art1", None, None, None),
        ("art2", "KG", "M", "s1"),  # duplicate — must collapse
        ("art1", "KG", "L", None),
    ]

    with patch("core.db_locks.acquire_advisory_xact_lock") as mock_lock:
        CurrentBalanceService.acquire_locks_for_entities(entity_keys)

    acquired = [call.args[0] for call in mock_lock.call_args_list]
    assert acquired == [
        "current_balance:art1:::",
        "current_balance:art1:KG:L:",
        "current_balance:art1:KG:M:s1",
        "current_balance:art2:KG:M:s1",
    ]


def _movement(share_article_id, unit, size, storage_id):
    return SimpleNamespace(
        share_article_id=share_article_id,
        unit=unit,
        size=size,
        storage_id=storage_id,
        date=datetime.datetime(2026, 4, 6, 12, tzinfo=datetime.UTC),
    )


def test_cascade_for_movements_processes_entities_sorted():
    # Deliberately unsorted, with a None-bearing entity and a duplicate.
    movements = [
        _movement("art2", "KG", "M", "s1"),
        _movement("art1", "KG", "M", "s1"),
        _movement("art1", None, None, None),
        _movement("art2", "KG", "M", "s1"),  # same entity as first
    ]

    seen: list[tuple] = []

    def _record(*, share_article_id, unit, size, storage_id, after_date):
        seen.append((share_article_id, unit, size, storage_id))
        return 0

    with patch.object(
        SnapshotService, "cascade_future_inventories", side_effect=_record
    ):
        SnapshotService.cascade_for_movements(movements)

    # One cascade per unique entity, in canonical (None-coerced) sorted order.
    assert seen == [
        ("art1", None, None, None),
        ("art1", "KG", "M", "s1"),
        ("art2", "KG", "M", "s1"),
    ]


def _correction_ref(share_article_id, unit, size, storage_id, movement_type):
    return SimpleNamespace(
        share_article_id=share_article_id,
        unit=unit,
        size=size,
        storage_id=storage_id,
        movement_type=movement_type,
        date=datetime.datetime(2026, 4, 6, 12, tzinfo=datetime.UTC),
    )


@pytest.mark.django_db
def test_recalculate_actual_corrections_locks_theoretical_sum_sorted(tenant):
    """``recalculate_actual_corrections`` must serialize with
    the count-entry path by taking the SAME ``theoretical_sum:*`` xact lock, once
    per dimension, in canonical (None-coerced) sorted order — so a recompute and a
    count entry can't net against different theoretical sets (write-skew), and two
    recomputes can't deadlock (AB/BA). The lock key is byte-for-byte the one
    ``GenericDocumentationService._sum_theoretical`` builds."""
    # Deliberately unsorted, with a None-bearing dimension and a duplicate.
    refs = [
        _correction_ref("art2", "KG", "M", "s1", "HARVEST"),
        _correction_ref("art1", "KG", "M", "s1", "HARVEST"),
        _correction_ref("art1", None, None, None, "HARVEST"),
        _correction_ref("art2", "KG", "M", "s1", "HARVEST"),  # duplicate — collapses
    ]

    with patch("core.db_locks.acquire_advisory_xact_lock") as mock_lock:
        recalculate_actual_corrections(refs)

    acquired = [call.args[0] for call in mock_lock.call_args_list]
    assert acquired == [
        "theoretical_sum:art1::::HARVEST",
        "theoretical_sum:art1:KG:M:s1:HARVEST",
        "theoretical_sum:art2:KG:M:s1:HARVEST",
    ]


def _queries_before_each_lock():
    """Patches the advisory lock to note, per key, how many queries ran
    before it; returns the patcher, the notes and the query capture."""
    captured = CaptureQueriesContext(connection)
    notes: list[tuple[str, int]] = []
    patcher = patch(
        "core.db_locks.acquire_advisory_xact_lock",
        side_effect=lambda key: notes.append((key, len(captured.captured_queries))),
    )
    return patcher, notes, captured


@pytest.mark.django_db
def test_a_cascade_takes_the_stock_lock_before_reading_the_later_counts(tenant):
    """A count saved meanwhile is then either seen by the cascade or computed
    after it commits, never against a balance the cascade is about to change."""
    patcher, notes, captured = _queries_before_each_lock()

    with captured, patcher:
        SnapshotService.cascade_future_inventories(
            share_article_id="art1",
            unit="KG",
            size="M",
            storage_id="s1",
            after_date=datetime.datetime(2026, 4, 6, 12, tzinfo=datetime.UTC),
        )

    assert notes[0] == ("current_balance:art1:KG:M:s1", 0)


@pytest.mark.django_db
def test_a_stock_count_takes_the_stock_lock_before_reading_the_days_count(tenant):
    """A harvest or purchase saved meanwhile then lands first and is counted,
    or waits and recomputes this count's correction in its own cascade."""
    share_article = ShareArticleFactory()
    storage = StorageFactory()
    patcher, notes, captured = _queries_before_each_lock()

    with captured, patcher:
        get_or_create_inventory(
            {
                "share_article_id": share_article.id,
                "unit": "KG",
                "size": "M",
                "storage_id": storage.id,
                "year": 2026,
                "delivery_week": 15,
                "day_number": 0,
            },
            defaults={"amount": 5},
        )

    assert notes[0] == (f"current_balance:{share_article.id}:KG:M:{storage.id}", 0)


def _first_takes(mock_lock) -> list[str]:
    """The locks in the order they were first taken: a held one is taken again
    without waiting."""
    return list(dict.fromkeys(call.args[0] for call in mock_lock.call_args_list))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("set_as_expected", "kind"),
    [
        (DocumentationSummaryService.bulk_set_as_expected, "harvest"),
        (DocumentationSummaryService.bulk_set_purchase_as_expected, "purchase"),
    ],
    ids=["harvest", "purchase"],
)
def test_set_as_expected_takes_all_sums_before_the_first_balance(
    tenant, set_as_expected, kind
):
    """Taken row by row, the second row's sum would be waited for with the
    first row's balance held, which a plan save takes the other way round."""
    storage = StorageFactory(is_short_term_harvest_storage=True)
    article_ids = sorted(
        ShareArticleFactory(is_purchased=kind == "purchase").pk for _ in range(2)
    )
    items = [
        {
            "year": 2026,
            "delivery_week": 15,
            "day_number": 1,
            "id": article_id,
            f"theoretical_{kind}_amount": Decimal("12"),
            f"theoretical_{kind}_unit": "KG",
            f"theoretical_{kind}_size": "M",
            "storage": storage.pk,
            "seller": None,
        }
        for article_id in reversed(article_ids)
    ]

    with patch("core.db_locks.acquire_advisory_xact_lock") as mock_lock:
        set_as_expected({"selectedData": items})

    entities = [f"{article_id}:KG:M:{storage.pk}" for article_id in article_ids]
    assert _first_takes(mock_lock) == [
        *(f"theoretical_sum:{entity}:{kind.upper()}" for entity in entities),
        *(f"current_balance:{entity}" for entity in entities),
    ]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "to_the_lower_id", [False, True], ids=["to-the-higher-id", "to-the-lower-id"]
)
def test_a_changed_storage_takes_both_balances_sorted(tenant, to_the_lower_id):
    storages = sorted([StorageFactory(), StorageFactory()], key=lambda s: s.pk)
    old, new = reversed(storages) if to_the_lower_id else storages
    share_article = ShareArticleFactory()
    harvest = GenericDocumentationService.create_with_related_objects(
        Harvest,
        {
            "year": 2026,
            "delivery_week": 15,
            "day_number": 1,
            "share_article": share_article,
            "unit": "KG",
            "size": "M",
            "storage": old,
            "amount": Decimal("5"),
        },
    )

    with patch("core.db_locks.acquire_advisory_xact_lock") as mock_lock:
        GenericDocumentationService.update_with_related_objects(
            harvest, {"storage": new}
        )

    balances = [
        key for key in _first_takes(mock_lock) if key.startswith("current_balance:")
    ]
    assert balances == [
        f"current_balance:{share_article.pk}:KG:M:{storage.pk}" for storage in storages
    ]
