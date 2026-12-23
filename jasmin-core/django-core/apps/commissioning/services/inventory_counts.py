"""Stock counts: the INVENTORY movements a physical count writes.

The count endpoints and the bulk count endpoints share these, so a count is
dated, deduplicated and cascaded the same way whichever endpoint writes it.
"""

from __future__ import annotations

from datetime import datetime
from datetime import time as dt_time
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.shared.money import to_decimal

from ..models import MovementShareArticle
from ..models.choices import MovementTypeOptions
from ..utils.iso_week_utils import week_day_to_date, week_day_window
from .current_balance_service import CurrentBalanceService
from .snapshot_service import SnapshotService


def inventory_datetime(year: int, delivery_week: int, day_number: int) -> datetime:
    """Convert (year, week, day_number-index) to a tz-aware datetime at 23:00.

    INVENTORY movements use 23:00 so they sort after all operational
    movements (harvests, allocations, etc.) which are recorded at noon.
    """
    cal_date = week_day_to_date(year, delivery_week, day_number)
    return timezone.make_aware(datetime.combine(cal_date, dt_time(23, 0, 0)))


def is_inventory_race(exc: IntegrityError | DjangoValidationError) -> bool:
    """True only for the ``one_inventory_per_entity_day`` unique violation — a
    concurrent writer created this entity-day's INVENTORY row first (a lost
    race that CONVERGES to an update).

    The race surfaces as EITHER exception type: ``MovementShareArticle.save()``
    runs ``full_clean()`` → ``validate_constraints()``, so when the winner is
    already committed and visible to the pre-INSERT SELECT it raises a Django
    ``ValidationError`` (message carries the constraint name); when the winner
    commits between that validation and the INSERT it's a DB ``IntegrityError``.
    Any OTHER error (an FK violation from a stale composite id, a genuine
    ``clean()`` failure) must propagate, not be swallowed."""
    cause = exc.__cause__
    constraint_name = getattr(getattr(cause, "diag", None), "constraint_name", "") or ""
    return (
        constraint_name.endswith("one_inventory_per_entity_day")
        or "one_inventory_per_entity_day" in str(exc).lower()
    )


def inventory_day_window(parsed: dict) -> tuple[datetime, datetime]:
    """The first and the last second of the day a parsed composite id names."""
    return week_day_window(
        parsed["year"], parsed["delivery_week"], parsed["day_number"]
    )


def _entity(parsed: dict) -> tuple[str, str, str, str | None]:
    return (
        str(parsed["share_article_id"]),
        parsed["unit"],
        parsed["size"],
        str(parsed["storage_id"]) if parsed["storage_id"] else None,
    )


def _locked_day_inventory(parsed: dict) -> MovementShareArticle | None:
    """The item's INVENTORY row of the day, locked."""
    day_start, day_end = inventory_day_window(parsed)
    return (
        MovementShareArticle.objects.select_for_update()
        .filter(
            movement_type=MovementTypeOptions.INVENTORY,
            share_article_id=parsed["share_article_id"],
            unit=parsed["unit"],
            size=parsed["size"],
            storage_id=parsed["storage_id"],
            date__gte=day_start,
            date__lte=day_end,
        )
        .order_by("-date")
        .first()
    )


def rebuild_inventory_day(parsed: dict) -> None:
    """Rebuild the day's snapshot baseline and cascade the later counts, after
    the day's INVENTORY row was written."""
    day_start, day_end = inventory_day_window(parsed)
    SnapshotService.rebuild_entity_day(
        *_entity(parsed),
        day_start=day_start,
        day_end=day_end,
        snapshot_date=inventory_datetime(
            parsed["year"], parsed["delivery_week"], parsed["day_number"]
        ),
    )


def record_counted_amount(
    inventory: MovementShareArticle, parsed: dict, counted: Decimal | float
) -> None:
    """Write an absolute counted value onto an EXISTING INVENTORY row and save it.

    ``amount`` holds the correction delta against the balance BEFORE this row,
    so this row's own stored correction is taken back out of the running balance
    before the new delta is derived. The day's snapshot baseline is then rebuilt
    and the later INVENTORY deltas re-cascaded, or every downstream balance
    keeps reflecting the old count.
    """
    counted = to_decimal(counted)
    _, day_end = inventory_day_window(parsed)
    running_balance = SnapshotService.compute_balance(*_entity(parsed), up_to=day_end)
    balance_before = running_balance - inventory.amount
    inventory.amount = counted - balance_before
    inventory.counted_amount = counted
    inventory.save()
    rebuild_inventory_day(parsed)


def get_or_create_inventory(
    parsed: dict, defaults: dict
) -> tuple[MovementShareArticle, bool]:
    """Find the day's INVENTORY movement, locked, or create one.

    ``defaults["amount"]`` is the counted value a new row records. ``None``
    creates a row nobody has counted yet: ``counted_amount`` stays empty and the
    correction is 0, so the row carries its flags and note and moves no balance.

    The item's stock lock comes before anything is read: a harvest or purchase
    saved meanwhile then either lands first and is counted, or waits and
    recomputes this count's correction in its own cascade.
    """
    CurrentBalanceService.acquire_locks_for_entities([_entity(parsed)])
    existing = _locked_day_inventory(parsed)
    if existing:
        return existing, False

    counted = None if defaults["amount"] is None else to_decimal(defaults["amount"])
    correction = Decimal("0")
    if counted is not None:
        # Remove stale snapshots before computing balance
        day_start, day_end = inventory_day_window(parsed)
        SnapshotService.delete_snapshots_for_entity(
            *_entity(parsed), date_from=day_start, date_to=day_end
        )
        correction = counted - SnapshotService.compute_balance(
            *_entity(parsed), up_to=day_end
        )

    try:
        # Savepoint so a lost race (one_inventory_per_entity_day) rolls
        # back ONLY this INSERT, not the caller's whole transaction.
        with transaction.atomic():
            inventory = MovementShareArticle.objects.create(
                date=inventory_datetime(
                    parsed["year"], parsed["delivery_week"], parsed["day_number"]
                ),
                movement_type=MovementTypeOptions.INVENTORY,
                share_article_id=parsed["share_article_id"],
                unit=parsed["unit"],
                size=parsed["size"],
                storage_id=parsed["storage_id"],
                counted_amount=counted,
                **{**defaults, "amount": correction},
            )
    except (IntegrityError, DjangoValidationError) as exc:
        # Only the one-inventory-per-entity-day race converges to an update. Any
        # other error (an FK violation from a stale composite id, a genuine
        # clean() failure) must not pass as a lost race.
        if not is_inventory_race(exc):
            raise
        existing = _locked_day_inventory(parsed)
        if existing is None:
            # The unique violation fired but no row is visible on re-fetch.
            raise
        return existing, False

    rebuild_inventory_day(parsed)
    return inventory, True
