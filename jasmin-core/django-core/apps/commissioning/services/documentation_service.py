from __future__ import annotations

import logging
from collections.abc import Sequence
from decimal import Decimal
from typing import Any, TypeVar

from django.db import models, transaction

from ..constants import PURCHASE_DAY
from ..models import (
    Harvest,
    MovementShareArticle,
    Purchase,
    TheoreticalHarvest,
    TheoreticalPurchase,
    Waste,
)
from ..models.choices import MovementTypeOptions
from ..utils import (
    clean_storage_fields,
    extract_selected_storage_id,
)
from ..utils.iso_week_utils import make_noon_datetime
from .current_balance_service import CurrentBalanceService
from .snapshot_service import SnapshotService

logger = logging.getLogger(__name__)

DocumentationModel = Harvest | Purchase | Waste
_DocumentationModelT = TypeVar("_DocumentationModelT", Harvest, Purchase, Waste)
# The kinds the planner writes empty placeholders for.
_PlannedModelT = TypeVar("_PlannedModelT", Harvest, Purchase)

# Maps model class → the FK field name on MovementShareArticle that points to it,
# and the callable that creates the movement for that type.
_MODEL_REGISTRY: dict[type[models.Model], str] = {
    Harvest: "harvest",
    Purchase: "purchase",
    Waste: "waste",
}

# The movement type each source FK writes.
_MOVEMENT_TYPE_BY_FK: dict[str, str] = {
    "harvest": MovementTypeOptions.HARVEST,
    "purchase": MovementTypeOptions.PURCHASE,
    "waste": MovementTypeOptions.WASTE,
}

# The planned amounts whose note the page shows on a documented row.
_PLANNED_MODELS: dict[type[models.Model], Any] = {
    Harvest: TheoreticalHarvest,
    Purchase: TheoreticalPurchase,
}

# What the planned and documented rows that show one note have in common.
SLOT_FIELDS = ("year", "delivery_week", "day_number", "share_article", "unit", "size")


def is_order_line_note(planned_model: Any, slot: dict[str, Any], note: Any) -> bool:
    """Whether ``note`` is that of an order line planned on ``slot``. The pages
    show it in the row and send it back with every save; a stored copy would
    outlive the line. Where the office wrote its own note over the planned row,
    the line's text doesn't show, so whoever sends it typed it."""
    if not note:
        return False
    return planned_model.objects.filter(
        order_content__note=note, note=note, **slot
    ).exists()


def _leave_out_order_line_note(
    model_class: type[models.Model],
    values: dict[str, Any],
    instance: models.Model | None = None,
) -> None:
    """Take the note out of a harvest's or purchase's ``values`` when it is an
    order line's. An edit's slot fields come from ``instance`` where the values
    don't name them."""
    planned_model = _PLANNED_MODELS.get(model_class)
    if planned_model is None or not values.get("note"):
        return
    slot = {
        field: values[field] if field in values else getattr(instance, field, None)
        for field in SLOT_FIELDS
    }
    if is_order_line_note(planned_model, slot, values["note"]):
        del values["note"]


class GenericDocumentationService:
    """Service for Harvest / Purchase / Waste CRUD with automatic Movement creation."""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def create_with_related_objects(
        model_class: type[_DocumentationModelT], validated_data: dict[str, Any]
    ) -> _DocumentationModelT:
        storage_id = extract_selected_storage_id(validated_data)
        clean_storage_fields(validated_data)
        if storage_id:
            validated_data["storage_id"] = storage_id
        _leave_out_order_line_note(model_class, validated_data)

        instance = model_class.objects.create(**validated_data)
        GenericDocumentationService._create_movement(instance)
        return instance

    @staticmethod
    @transaction.atomic
    def update_with_related_objects(
        instance: _DocumentationModelT, validated_data: dict[str, Any]
    ) -> _DocumentationModelT:
        storage_id = extract_selected_storage_id(validated_data)
        clean_storage_fields(validated_data)
        if storage_id:
            validated_data["storage_id"] = storage_id
        _leave_out_order_line_note(type(instance), validated_data, instance)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        GenericDocumentationService._upsert_movement(instance)
        return instance

    @staticmethod
    @transaction.atomic
    def create_or_fill_placeholder(
        model_class: type[_PlannedModelT], validated_data: dict[str, Any]
    ) -> _PlannedModelT:
        """Create a harvest or purchase, or fill the empty planning placeholder
        its values land on (see ``empty_placeholder``)."""
        placeholder = GenericDocumentationService.empty_placeholder(
            model_class, validated_data, lock=True
        )
        if placeholder is not None:
            return GenericDocumentationService.update_with_related_objects(
                placeholder, validated_data
            )
        return GenericDocumentationService.create_with_related_objects(
            model_class, validated_data
        )

    @staticmethod
    def empty_placeholder(
        model_class: type[_PlannedModelT],
        values: dict[str, Any],
        *,
        lock: bool = False,
    ) -> _PlannedModelT | None:
        """The row a new harvest or purchase with these values would duplicate,
        while nothing has been documented on it yet (``amount`` NULL): the
        placeholder the planner writes for a planned harvest or purchase, on the
        same slot and storage, and for a purchase the same supplier. A new entry
        fills it rather than adding a second row the office can't tell apart
        from it, or being refused for a row it can't see: a harvest's
        placeholder stays on its day when the plan moves to another, and the
        documentation shows no row without a plan or an amount. A finalized
        harvest is left as it is."""
        kind_filter: dict[str, Any] = (
            {"seller": values.get("seller")}
            if model_class is Purchase
            else {"is_finalized": False}
        )
        rows = model_class.objects.filter(
            year=values["year"],
            delivery_week=values["delivery_week"],
            day_number=values.get("day_number"),
            share_article=values.get("share_article"),
            unit=values.get("unit"),
            size=values.get("size"),
            storage=extract_selected_storage_id(values) or values.get("storage"),
            amount__isnull=True,
            **kind_filter,
        )
        return (rows.select_for_update() if lock else rows).first()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _carries_theoreticals(instance: DocumentationModel) -> bool:
        """Return *True* when the storage is a HARVEST storage (short OR long
        term) — i.e. one that holds theoretical HARVEST/PURCHASE movements, so an
        actual count against it must run in correction mode (``amount = counted −
        Σtheoretical``), not as a plain add. A ``comes_from_long_term`` line plans
        its harvest onto the LONG-term storage (Storage.select_harvest), so that
        storage carries theoreticals exactly like the short-term one — gating only
        on short-term double-counts the long-term theoretical."""
        storage = instance.storage
        return (
            storage.is_short_term_harvest_storage
            or storage.is_long_term_harvest_storage
        )

    # Types that have theoretical counterparts (Harvest, Purchase).
    # Waste has no theoretical — it's always an absolute outflow.
    _CORRECTION_TYPES: set[str] = {"harvest", "purchase"}

    @staticmethod
    def movement_day_number(day_number: int | None, movement_type: str) -> int:
        """The weekday a movement is dated on. The office records purchases per
        week, without one: a purchase lands on ``PURCHASE_DAY`` with its planned
        purchase, so the two net. Anything else without a weekday is dated
        Monday.
        """
        if day_number is not None:
            return day_number
        return PURCHASE_DAY if movement_type == MovementTypeOptions.PURCHASE else 0

    @staticmethod
    def _movement_kwargs(instance: DocumentationModel) -> dict[str, Any]:
        """Return the common fields for creating a ``MovementShareArticle``.

        For Harvest / Purchase on a harvest storage (short OR long term) the
        movement is a *correction* of the day's theoretical movements:
        ``counted_amount`` keeps the number entered, and ``amount`` starts at
        it until the re-net in ``_create_movement`` subtracts the day's planned
        amount.

        For Waste the amount is always negated and used directly.
        """
        fk_field = _MODEL_REGISTRY.get(type(instance))
        if fk_field is None:
            raise ValueError(f"Unsupported model: {type(instance).__name__}")

        mtype = _MOVEMENT_TYPE_BY_FK[fk_field]
        day_number = GenericDocumentationService.movement_day_number(
            instance.day_number, mtype
        )

        base = {
            "date": make_noon_datetime(
                instance.year, instance.delivery_week, day_number
            ),
            "movement_type": mtype,
            fk_field: instance,
            "share_article": instance.share_article,
            "unit": instance.unit,
            "size": instance.size,
            "storage": instance.storage,
            "note": instance.note,
            "is_theoretical": False,
        }

        if isinstance(instance, Waste):
            raw = instance.amount or 0
            base["amount"] = -abs(raw) if raw else 0
            return base

        base["amount"] = Decimal(str(instance.amount or 0))
        if GenericDocumentationService._carries_theoreticals(instance):
            base["counted_amount"] = base["amount"]
        return base

    @staticmethod
    @transaction.atomic
    def _create_movement(instance: DocumentationModel) -> MovementShareArticle | None:
        fk_field = _MODEL_REGISTRY.get(type(instance))
        # Skip placeholder Harvest/Purchase on a harvest storage (short OR long
        # term, amount=None) — theoreticals already cover stock for that dimension.
        if (
            fk_field in GenericDocumentationService._CORRECTION_TYPES
            and instance.amount is None
            and GenericDocumentationService._carries_theoreticals(instance)
        ):
            return None

        kwargs = GenericDocumentationService._movement_kwargs(instance)
        movement = MovementShareArticle.objects.create(**kwargs)
        corrected: list[MovementShareArticle] = []
        if movement.counted_amount is not None:
            from .theoretical_objects import recalculate_actual_corrections

            # Subtracts the day's planned amount from one of its corrections;
            # this one may take it over from another.
            recalculate_actual_corrections([movement], collect_movements=corrected)
            movement.refresh_from_db(fields=["amount"])
        SnapshotService.cascade_for_movements([movement, *corrected])
        return movement

    @staticmethod
    def lock_stock(
        instances: Sequence[DocumentationModel],
        old_movements: Sequence[MovementShareArticle] = (),
    ) -> None:
        """Take the stock locks that saving these rows needs, before the first
        movement is touched: every ``theoretical_sum`` lock, then every
        ``current_balance`` one, each kind in its canonical order. Taken row by
        row, or the new storage before the old one, two overlapping writes
        could deadlock. Must be called inside the caller's transaction."""
        from .theoretical_objects import correction_dimension, lock_theoretical_sums

        dimensions = {
            correction_dimension(movement)
            for movement in old_movements
            if movement.counted_amount is not None
        }
        for instance in instances:
            fk_field = _MODEL_REGISTRY[type(instance)]
            if fk_field in GenericDocumentationService._CORRECTION_TYPES:
                dimensions.add(
                    (
                        str(instance.share_article_id),
                        instance.unit,
                        instance.size,
                        str(instance.storage_id) if instance.storage_id else None,
                        _MOVEMENT_TYPE_BY_FK[fk_field],
                    )
                )
        lock_theoretical_sums(dimensions)

        rows: list[DocumentationModel | MovementShareArticle] = [
            *instances,
            *old_movements,
        ]
        CurrentBalanceService.acquire_locks_for_entities(
            (row.share_article_id, row.unit, row.size, row.storage_id) for row in rows
        )

    @staticmethod
    @transaction.atomic
    def _upsert_movement(instance: DocumentationModel) -> MovementShareArticle | None:
        """Delete the existing movement (if any) and recreate it from current data.

        The day the old correction leaves is re-netted, as it may have carried
        that day's theoretical. A purchase without a weekday also has the
        movements of its additional planned amounts re-synced, so they stay on
        its day.
        """
        from .theoretical_objects import recalculate_actual_corrections

        fk_field = _MODEL_REGISTRY.get(type(instance))
        if fk_field is None:
            raise ValueError(f"Unsupported model: {type(instance).__name__}")

        # Capture old movements so we can cascade for their entities too
        # (the entity may have changed, e.g. different storage).
        old_movements = list(
            MovementShareArticle.objects.filter(**{fk_field: instance})
        )
        old_corrections = [m for m in old_movements if m.counted_amount is not None]
        GenericDocumentationService.lock_stock([instance], old_movements)

        MovementShareArticle.objects.filter(**{fk_field: instance}).delete()

        if isinstance(instance, Purchase) and instance.day_number is None:
            GenericDocumentationService._resync_additional_purchases(instance)

        # _create_movement may return None for placeholder Harvest/Purchase.
        new_movement = GenericDocumentationService._create_movement(instance)

        if old_movements:
            corrected: list[MovementShareArticle] = []
            if old_corrections:
                recalculate_actual_corrections(
                    old_corrections, collect_movements=corrected
                )
            SnapshotService.cascade_for_movements([*old_movements, *corrected])

        return new_movement

    @staticmethod
    def _resync_additional_purchases(instance: Purchase) -> None:
        """Re-sync the movements of the purchase's additional planned amounts
        (``AdditionalTheoreticalPurchase`` rows with its key, its seller and no
        weekday either), so they are dated on its day."""
        from ..models import AdditionalTheoreticalPurchase
        from .documentation_summary_service import DocumentationSummaryService

        additional_entries = AdditionalTheoreticalPurchase.objects.filter(
            year=instance.year,
            delivery_week=instance.delivery_week,
            day_number__isnull=True,
            share_article_id=instance.share_article_id,
            unit=instance.unit,
            size=instance.size,
            storage_id=instance.storage_id,
            seller_id=instance.seller_id,
        )
        for additional_entry in additional_entries:
            DocumentationSummaryService._sync_additional_movement(
                additional_entry,
                additional_entry.amount,
                {
                    "year": additional_entry.year,
                    "delivery_week": additional_entry.delivery_week,
                    "day_number": None,
                    "unit": additional_entry.unit,
                    "size": additional_entry.size,
                },
                additional_entry.share_article,
                additional_entry.storage,
                "additional_theoretical_purchase",
                MovementTypeOptions.PURCHASE,
            )
