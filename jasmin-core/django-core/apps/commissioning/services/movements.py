"""
Shared service for creating MovementShareArticle records from
ShareContent and OrderContent sources.

Both sources follow the same algorithm:
1. Determine the packing datetime (packing_day at 12:00, with ISO-week rollback).
2. Query available stock per storage from each storage's latest snapshot or
   count and the movements after it, past the CurrentStockBalance projection
   (smallest-first, but for a washed or cleaned line the short-term storage
   first).
3. Allocate the required amount across storages.
4. Bulk-create the movements and cascade snapshots.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from django.db import transaction

from ..models import (
    MovementShareArticle,
    ShareArticle,
    Storage,
)
from ..utils.iso_week_utils import compute_rolled_back_week, make_noon_datetime
from .snapshot_service import SnapshotService

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────
# Normalised descriptor for a movement source
# ──────────────────────────────────────────────────────


class MovementSourceData:
    """Unified view of a ShareContent or OrderContent for movement creation."""

    def __init__(
        self,
        *,
        year: int,
        delivery_week: int,
        delivery_day: int,
        packing_day: int,
        share_article: ShareArticle,
        unit: str | None,
        size: str | None,
        amount: Decimal,
        movement_type: str,
        # Exactly one of these must be set:
        share_content=None,
        order_content=None,
    ):
        self.year = year
        self.delivery_week = delivery_week
        self.delivery_day = delivery_day
        self.packing_day = packing_day
        self.share_article = share_article
        self.unit = unit
        self.size = size
        self.amount = Decimal(str(amount))
        self.movement_type = movement_type
        self.share_content = share_content
        self.order_content = order_content

    @property
    def source_kwargs(self) -> dict[str, Any]:
        """FK kwarg for the movement's source."""
        if self.share_content is not None:
            return {"share_content": self.share_content}
        return {"order_content": self.order_content}

    @property
    def washed_or_cleaned(self) -> bool:
        """Whether the line packs goods that were washed or cleaned for it."""
        line = (
            self.share_content if self.share_content is not None else self.order_content
        )
        return bool(line.washing or line.cleaning)


# ──────────────────────────────────────────────────────
# Stock allocation helper
# ──────────────────────────────────────────────────────


def allocatable_amount(stock_data: Mapping[str, Any]) -> Any | None:
    """What one storage holds for the packing to draw on, from a stock
    reading's row: its count where one was entered that day, else its
    calculated stock; ``None`` when that is nothing or below."""
    current_amount = stock_data.get("current_stock_amount")
    if current_amount is None:
        current_amount = stock_data.get("theoretical_current_stock", 0)
    return current_amount if current_amount and current_amount > 0 else None


def calculate_current_stock_for_allocation(
    share_article: ShareArticle,
    unit: str,
    size: str,
    stock_map: dict,
    first_storage: Storage | None = None,
) -> list[dict[str, Any]]:
    """Return available stock per storage location, sorted smallest-first;
    ``first_storage``, when given, comes before the others whatever it holds.

    ``stock_map`` is the day's
    ``StockService.get_current_stock_without_projection`` result. It may hold
    other articles, units and sizes too: only the entries of this one are read,
    so a batch builds one map per day rather than one per article.
    """
    available_stocks: list[dict[str, Any]] = []
    for (share_article_id, s_unit, s_size, storage_id), stock_data in stock_map.items():
        if share_article_id == share_article.id and s_unit == unit and s_size == size:
            current_amount = allocatable_amount(stock_data)
            if current_amount is not None:
                available_stocks.append(
                    {"storage_id": storage_id, "amount": current_amount}
                )

    available_stocks.sort(
        key=lambda stock: (
            first_storage is None or stock["storage_id"] != first_storage.pk,
            stock["amount"],
        )
    )
    return available_stocks


# ──────────────────────────────────────────────────────
# Packing datetime helper
# ──────────────────────────────────────────────────────


def _compute_packing_datetime(
    year: int,
    delivery_week: int,
    packing_day: int,
    delivery_day: int,
):
    """Return an aware datetime at noon on the packing day_number (ISO-week safe)."""
    rolled_year, rolled_week = compute_rolled_back_week(
        year, delivery_week, packing_day, delivery_day
    )
    return make_noon_datetime(rolled_year, rolled_week, packing_day)


# ──────────────────────────────────────────────────────
# Main entry point
# ──────────────────────────────────────────────────────


@transaction.atomic
def create_movements(
    sources: list[MovementSourceData],
    *,
    collect_movements: list[MovementShareArticle] | None = None,
) -> list[MovementShareArticle]:
    """Create movements for a batch of source items with stock allocation.

    Algorithm per source:
    1. Compute packing datetime (packing_day at 12:00 with week rollback).
    2. Query available stock (smallest-first, but for a washed or cleaned line
       the short-term storage first).
    3. If no stock → single negative movement against short-term storage.
    4. If stock exists → allocate across storages until the full amount is covered.
    5. Bulk-create all movements and cascade snapshots.

    ``collect_movements``: when given, step 5's snapshot cascade is deferred —
    the created movements are appended to the list and the caller runs one
    union ``cascade_for_movements`` at the end of its transaction (a single
    sorted ``current_balance:*`` advisory-lock pass instead of one pass per
    creation step; see ``ShareContentService.recompute_for_shares``).
    """
    short_term_storage = Storage.short_term_harvest()
    # Washing and cleaning move the goods from the long-term into the short-term
    # storage, so a washed or cleaned line is packed from there first: taken from
    # the smallest stock, it could draw on goods still unwashed. Without a
    # long-term storage nothing is moved, and a smaller rest elsewhere goes first.
    washed_goods_storage = (
        short_term_storage
        if any(src.washed_or_cleaned for src in sources)
        and Storage.long_term_harvest() is not None
        else None
    )

    # ── Lock affected share articles to serialize concurrent allocations ──
    # ``order_by("id")`` (over sorted ids) so two concurrent recomputes acquire
    # the row locks in the SAME order — without it the lock order is
    # plan-dependent, the classic AB/BA deadlock the sibling services
    # (share_content_service / order_content_service) already guard against.
    # ``no_key``, as a count or harvest of the article saved meanwhile only checks
    # its foreign key at commit and must not wait for this lock.
    article_ids = sorted({src.share_article.id for src in sources})
    if article_ids:
        list(
            ShareArticle.objects.filter(id__in=article_ids)
            .select_for_update(no_key=True)
            .order_by("id")
        )

    # ── Pre-compute stock & collect storage IDs ──
    # The stock comes from each storage's latest snapshot or count and the
    # movements after it (``get_current_stock_without_projection``), never from
    # the ``CurrentStockBalance`` projection: a recompute deletes the old
    # movements and defers the cascade that would bring the projection up to
    # date, so on the packing day it would still count the deleted movements and
    # split the new ones across the wrong storages.
    #
    # The query is scoped to the ARTICLES these sources actually need
    # (``entity_filter``), not the whole ledger: a source's allocation only reads
    # its own (article, unit, size), and an unscoped sum would aggregate every
    # article's movements once per snapshot — a near full-ledger scan once per
    # week on a season-wide recompute, run synchronously while the
    # Share/ShareArticle row locks are held. We still compute each snapshot once
    # (all sources read the same pre-bulk_create DB state).
    from .stock_service import StockService

    stock_map_by_snapshot: dict[tuple[int, int, int], dict] = {}
    stock_cache: dict[int, list[dict[str, Any]]] = {}
    # Remember each source's snapshot key so Phase 2 can scope the shared
    # per-storage consumption counter to the exact snapshot.
    snapshot_key_by_src: dict[int, tuple[int, int, int]] = {}
    all_storage_ids: set[Any] = set()
    snapshot_entity_filter = {"share_article_id": article_ids} if article_ids else None

    for src in sources:
        # As-of alignment: the movement is DATED at the
        # week-rollback week (``_compute_packing_datetime`` → the previous ISO
        # week when ``packing_day > delivery_day``), so its allocation stock
        # must be read as-of that SAME rolled-back week. Reading at the delivery
        # week would pull in 7 extra days of movements and skew the per-storage
        # allocation.
        rolled_year, rolled_week = compute_rolled_back_week(
            src.year, src.delivery_week, src.packing_day, src.delivery_day
        )
        snapshot_key = (rolled_year, rolled_week, src.packing_day)
        stock_map = stock_map_by_snapshot.get(snapshot_key)
        if stock_map is None:
            stock_map = StockService.get_current_stock_without_projection(
                rolled_year,
                rolled_week,
                src.packing_day,
                entity_filter=snapshot_entity_filter,
            )
            stock_map_by_snapshot[snapshot_key] = stock_map
        stocks = stock_cache[id(src)] = calculate_current_stock_for_allocation(
            share_article=src.share_article,
            unit=src.unit,
            size=src.size,
            stock_map=stock_map,
            first_storage=washed_goods_storage if src.washed_or_cleaned else None,
        )
        snapshot_key_by_src[id(src)] = snapshot_key
        for s in stocks:
            if s["storage_id"]:
                all_storage_ids.add(s["storage_id"])

    storage_by_id: dict[Any, Storage] = (
        {s.id: s for s in Storage.objects.filter(id__in=all_storage_ids)}
        if all_storage_ids
        else {}
    )

    # ── Build movements ──
    movements_to_create: list[MovementShareArticle] = []

    # Shared per-storage availability across sibling sources: two sources that
    # read the SAME snapshot AND the same (article, unit, size, storage) draw
    # from the SAME physical stock, so decrement it as each consumes — otherwise
    # every sibling allocates against the FULL amount and parks a phantom deficit
    # on that storage. Keyed by the snapshot
    # (rolled_year, rolled_week, packing_day) + (article, unit, size, storage) so
    # it never bleeds across weeks/snapshots. Sources draw in list order.
    consumed_by_key: dict[tuple, Decimal] = defaultdict(Decimal)

    for src in sources:
        packing_dt = _compute_packing_datetime(
            src.year,
            src.delivery_week,
            src.packing_day,
            src.delivery_day,
        )

        available_stocks = stock_cache[id(src)]
        total_amount = abs(src.amount)

        base_kwargs = {
            "date": packing_dt,
            "movement_type": src.movement_type,
            "share_article": src.share_article,
            "unit": src.unit,
            "size": src.size,
            **src.source_kwargs,
        }

        if not available_stocks:
            if short_term_storage is not None:
                movements_to_create.append(
                    MovementShareArticle(
                        **base_kwargs,
                        amount=-total_amount,
                        storage=short_term_storage,
                    )
                )
            continue

        remaining = total_amount
        snapshot_key = snapshot_key_by_src[id(src)]
        for stock in available_stocks:
            if remaining <= 0:
                break

            storage_id = stock["storage_id"]
            key = (
                *snapshot_key,
                src.share_article.id,
                src.unit,
                src.size,
                storage_id,
            )
            # What's left on this storage after earlier siblings drew from it.
            stock_amount = Decimal(str(stock["amount"])) - consumed_by_key[key]
            if stock_amount <= 0:
                continue
            take = min(remaining, stock_amount)
            storage_obj = storage_by_id.get(storage_id) if storage_id else None

            movements_to_create.append(
                MovementShareArticle(
                    **base_kwargs,
                    amount=-take,
                    storage=storage_obj,
                )
            )
            remaining -= take
            consumed_by_key[key] += take

        # Stock ran out before covering the full demand. Record the uncovered
        # remainder against short-term storage so the ledger's total outflow
        # equals the requested amount — otherwise ``theoretical_current_stock``
        # stays too high by ``remaining`` and corrupts downstream balance /
        # offer / forecast calculations. Mirrors the no-stock branch above.
        if remaining > 0 and short_term_storage is not None:
            movements_to_create.append(
                MovementShareArticle(
                    **base_kwargs,
                    amount=-remaining,
                    storage=short_term_storage,
                )
            )

    # ── Persist & cascade ──
    if movements_to_create:
        created = list(MovementShareArticle.objects.bulk_create(movements_to_create))
        if collect_movements is not None:
            collect_movements.extend(created)
        else:
            SnapshotService.cascade_for_movements(created)
        return created
    return []
