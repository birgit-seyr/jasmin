from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from typing import Any, Literal, TypedDict

from django.db import transaction
from django.db.models import F, Q, QuerySet
from isoweek import Week

from ..constants import PURCHASE_DAY
from ..errors import DocumentedAmountDiffers, ResellerNotFound, StorageNotFound
from ..models import (
    AdditionalTheoreticalCleanAmount,
    AdditionalTheoreticalHarvest,
    AdditionalTheoreticalPurchase,
    AdditionalTheoreticalWashAmount,
    CleanAmount,
    Crate,
    Harvest,
    MovementShareArticle,
    Purchase,
    Reseller,
    ShareArticle,
    Storage,
    TheoreticalCleanAmount,
    TheoreticalHarvest,
    TheoreticalPurchase,
    TheoreticalWashAmount,
    WashAmount,
)
from ..models.choices import MovementTypeOptions
from ..services.additional_amounts import additional_writes, refuse_past_day_change
from ..services.available_stock import without_the_goods_still_to_pack
from ..services.documentation_service import (
    SLOT_FIELDS,
    GenericDocumentationService,
    is_order_line_note,
)
from ..services.documentation_stock import StockKey, calculate_theoretical_stock
from ..services.purchase_organic import add_organic_status
from ..services.purchase_plan_rows import (
    requested_purchase_rows,
    row_amount_per_pu,
    rows_with_their_plans,
)
from ..services.stock_service import StockService
from ..utils import (
    build_storage_fields,
    sort_share_articles,
)
from ..utils.iso_week_utils import make_noon_datetime, previous_day_stock_coordinates
from ..utils.lookup import get_or_404

# Type definitions
ModelType = Literal["harvest", "purchase", "washamount", "cleanamount"]
GroupingKey = tuple[
    str, str, str | None, int | None, str
]  # (share_article_id, unit, size, day_number, storage_id)
Amount = Decimal | int  # The sum of no entries is the int 0.


class ModelManagers(TypedDict):
    theoretical: Any
    additional: Any
    actual: Any


class GroupedData(TypedDict):
    share_article_id: str | None
    share_article_name: str
    unit: str | None
    size: str | None
    theoretical_entries: list[Any]
    additional_entries: list[Any]
    actual_entries: list[Any]


class DocumentationSummaryService:
    MODEL_MAPPING = {
        "harvest": {
            "theoretical": TheoreticalHarvest,
            "additional": AdditionalTheoreticalHarvest,
            "actual": Harvest,
        },
        "purchase": {
            "theoretical": TheoreticalPurchase,
            "additional": AdditionalTheoreticalPurchase,
            "actual": Purchase,
        },
        "washamount": {
            "theoretical": TheoreticalWashAmount,
            "additional": AdditionalTheoreticalWashAmount,
            "actual": WashAmount,
        },
        "cleanamount": {
            "theoretical": TheoreticalCleanAmount,
            "additional": AdditionalTheoreticalCleanAmount,
            "actual": CleanAmount,
        },
    }

    # FK field on MovementShareArticle for each additional-theoretical model.
    _ADDITIONAL_FK_FIELD: dict[str, str] = {
        "harvest": "additional_theoretical_harvest",
        "purchase": "additional_theoretical_purchase",
        "washamount": "additional_theoretical_wash_amount",
        "cleanamount": "additional_theoretical_clean_amount",
    }
    _MOVEMENT_TYPE: dict[str, str] = {
        "harvest": MovementTypeOptions.HARVEST,
        "purchase": MovementTypeOptions.PURCHASE,
        "washamount": MovementTypeOptions.WASH,
        "cleanamount": MovementTypeOptions.CLEAN,
    }

    @staticmethod
    def _get_managers(model: ModelType, is_past: bool = False) -> ModelManagers:
        """Get the appropriate managers based on model type and past flag.

        Uses ``active.for_period(is_past)`` so that:
        - ``is_past=False`` → fast, recent-only queryset (cutoff window).
        - ``is_past=True`` → full queryset including archived records.
        """
        mapping = DocumentationSummaryService.MODEL_MAPPING[model]
        return {
            "theoretical": mapping["theoretical"].active.for_period(is_past=is_past),
            "additional": mapping["additional"].active.for_period(is_past=is_past),
            "actual": mapping["actual"].active.for_period(is_past=is_past),
        }

    @staticmethod
    def _get_short_term_storage() -> Storage | None:
        """Get the short-term harvest storage."""
        return Storage.short_term_harvest()

    @staticmethod
    def _build_base_filter(
        year: int,
        delivery_week: int,
        day_number: int | None = None,
        is_preparation_lists: bool = False,
    ) -> Q:
        """Build base query filter for harvest/purchase queries."""
        base_filter = Q(year=year, delivery_week=delivery_week)

        if day_number is not None:
            base_filter &= Q(day_number=day_number)

        if is_preparation_lists:
            short_term_storage = DocumentationSummaryService._get_short_term_storage()
            if short_term_storage:
                base_filter &= Q(storage=short_term_storage)

        return base_filter

    @staticmethod
    def _get_grouping_key(entry: Any) -> GroupingKey:
        """Create grouping key from an entry."""
        return (
            entry.share_article.id,
            entry.unit,
            entry.size,
            entry.day_number,
            entry.storage_id,
        )

    @staticmethod
    def _fetch_entry_querysets(
        managers: ModelManagers,
        base_filter: Q,
        single_id: str | None = None,
        model: ModelType = "harvest",
    ) -> tuple[QuerySet, QuerySet, QuerySet]:
        """Fetch theoretical, additional, and actual data."""
        theoretical_manager = managers["theoretical"]
        additional_manager = managers["additional"]
        actual_manager = managers["actual"]

        # Model-specific select_related for actual data
        actual_select = ["share_article"]
        if model == "harvest":
            actual_select.append("harvesting_crate")
        elif model == "purchase":
            actual_select.extend(["seller", "seller__contact"])

        if single_id:
            try:
                actual_entry = actual_manager.get(id=single_id)
                base_filter &= Q(
                    share_article=actual_entry.share_article,
                    unit=actual_entry.unit,
                    size=actual_entry.size,
                )
                # Which purchase shows the plan depends on the other suppliers'
                # rows of its slot; ``get_summary`` keeps the one row after.
                actual_data = actual_manager.filter(
                    base_filter if model == "purchase" else Q(id=single_id)
                ).select_related(*actual_select)
            except (
                Harvest.DoesNotExist,
                Purchase.DoesNotExist,
                WashAmount.DoesNotExist,
                CleanAmount.DoesNotExist,
            ):
                return (
                    theoretical_manager.none(),
                    additional_manager.none(),
                    actual_manager.none(),
                )
        else:
            actual_data = actual_manager.filter(base_filter).select_related(
                *actual_select
            )

        theoretical_select = ["share_article"]
        if model == "harvest":
            theoretical_select.extend(["forecast", "forecast__plot"])

        theoretical_data = theoretical_manager.filter(base_filter).select_related(
            *theoretical_select
        )
        additional_data = additional_manager.filter(base_filter).select_related(
            "share_article"
        )

        return theoretical_data, additional_data, actual_data

    @staticmethod
    def _get_theoretical_stock_map(
        model: ModelType,
        year: int,
        delivery_week: int,
        day_number: int | None,
        single_id: str | None,
        actual_manager: Any,
    ) -> dict[StockKey, dict[str, Any]]:
        """Get theoretical current stock map for entities."""
        entity_filter = None
        if single_id:
            try:
                actual_entry = actual_manager.get(id=single_id)
                entity_filter = {
                    "share_article_id": actual_entry.share_article_id,
                    "unit": actual_entry.unit,
                    "size": actual_entry.size,
                }
            except (
                Harvest.DoesNotExist,
                Purchase.DoesNotExist,
                WashAmount.DoesNotExist,
                CleanAmount.DoesNotExist,
            ):
                pass

        # The stock is read at the close of the day before. No ``day_number``
        # asks for the whole delivery week, which begins on its Monday.
        first_day = Week(year, delivery_week).day(
            PURCHASE_DAY if model == "purchase" else int(day_number or 0)
        )
        day_before = previous_day_stock_coordinates(first_day)
        stock_map = StockService.get_theoretical_current_stock(
            year=day_before.year,
            delivery_week=day_before.week,
            day_number=day_before.day_index,
            entity_filter=entity_filter,
        )
        if model == "purchase":
            # An article is bought once a week, so the goods of the purchase
            # before are packed by now and what is in stock is left over.
            return stock_map
        return without_the_goods_still_to_pack(stock_map, first_day)

    @staticmethod
    def _group_entries(
        theoretical_data: QuerySet,
        additional_data: QuerySet,
        actual_data: QuerySet,
    ) -> dict[GroupingKey, GroupedData]:
        """Group entries by share article, unit, size, day and storage."""
        grouped_data: dict[GroupingKey, GroupedData] = defaultdict(
            lambda: {
                "share_article_id": None,
                "share_article_name": "",
                "unit": None,
                "size": None,
                "theoretical_entries": [],
                "additional_entries": [],
                "actual_entries": [],
            }
        )

        # Process theoretical data
        for entry in theoretical_data:
            key = DocumentationSummaryService._get_grouping_key(entry)
            grouped_data[key]["share_article_id"] = entry.share_article.id
            grouped_data[key]["share_article_name"] = entry.share_article.name
            grouped_data[key]["unit"] = entry.unit
            grouped_data[key]["size"] = entry.size
            grouped_data[key]["theoretical_entries"].append(entry)

        # Process additional theoretical data
        for entry in additional_data:
            key = DocumentationSummaryService._get_grouping_key(entry)
            grouped_data[key]["share_article_id"] = entry.share_article.id
            grouped_data[key]["share_article_name"] = entry.share_article.name
            grouped_data[key]["unit"] = entry.unit
            grouped_data[key]["size"] = entry.size
            grouped_data[key]["additional_entries"].append(entry)

        # Process actual data
        for entry in actual_data:
            key = DocumentationSummaryService._get_grouping_key(entry)
            grouped_data[key]["share_article_id"] = entry.share_article.id
            grouped_data[key]["share_article_name"] = entry.share_article.name
            grouped_data[key]["unit"] = entry.unit
            grouped_data[key]["size"] = entry.size
            grouped_data[key]["actual_entries"].append(entry)

        return grouped_data

    @staticmethod
    def _calculate_sums(
        theoretical_entries: list[Any],
        additional_entries: list[Any],
        model: ModelType,
    ) -> tuple[
        Amount, Amount, Amount | None, Amount | None, Amount | None, Amount | None
    ]:
        """Calculate various sum totals for entries."""
        theoretical_sum = sum(entry.amount or 0 for entry in theoretical_entries)
        additional_sum = sum(entry.amount or 0 for entry in additional_entries)

        if model == "harvest":
            theoretical_sum_share = sum(
                entry.amount or 0
                for entry in theoretical_entries
                if not entry.for_order_content
            )
            theoretical_sum_order = sum(
                entry.amount or 0
                for entry in theoretical_entries
                if entry.for_order_content
            )
            additional_sum_share = sum(
                entry.amount or 0
                for entry in additional_entries
                if entry.for_share_content
            )
            additional_sum_order = sum(
                entry.amount or 0
                for entry in additional_entries
                if entry.for_order_content
            )
            return (
                theoretical_sum,
                additional_sum,
                theoretical_sum_share,
                theoretical_sum_order,
                additional_sum_share,
                additional_sum_order,
            )

        return theoretical_sum, additional_sum, None, None, None, None

    @staticmethod
    def _get_forecast_fields(
        theoretical_entries: list[Any],
    ) -> tuple[str | None, str | None, str | None]:
        """Extract forecast information from theoretical entries."""
        if not theoretical_entries:
            return None, None, None

        forecast = getattr(theoretical_entries[0], "forecast", None)
        if forecast is None:
            return None, None, None
        # A forecast needs no plot; its bed number and note count without one.
        plot = forecast.plot
        return forecast.bed_number, forecast.note, plot.name if plot else None

    @staticmethod
    def _build_result_entry(
        entry: Any,
        model: ModelType,
        share_article_id: str,
        unit: str,
        size: str | None,
        theoretical_sum: Amount,
        additional_sum: Amount,
        theoretical_id: str | None,
        additional_id: str | None,
        forecast_info: tuple[str | None, str | None, str | None],
        theoretical_current_stock: Decimal | None,
        harvest_sums: tuple[Amount, Amount, Amount, Amount] | None = None,
        theoretical_current_stock_share_content: Decimal | None = None,
        theoretical_current_stock_order_content: Decimal | None = None,
        theoretical_note: str = "",
    ) -> dict[str, Any]:
        """Build a single result entry."""
        field_prefix = model
        forecast_bed_number, forecast_note, forecast_plot_name = forecast_info

        storage_fields = {}
        if model in ["harvest", "purchase"]:
            storage_fields = build_storage_fields(entry)

        result_entry = {
            "id": entry.id,
            "share_article": share_article_id,
            "share_article_name": entry.share_article.name,
            "unit": unit,
            "size": size,
            f"{field_prefix}_amount": entry.amount,
            f"theoretical_{field_prefix}_amount": theoretical_sum,
            "theoretical_id": theoretical_id,
            "additional_id": additional_id,
            f"additional_theoretical_{field_prefix}_amount": additional_sum,
            "forecast_plot_name": forecast_plot_name,
            "forecast_bed_number": forecast_bed_number,
            "forecast_note": forecast_note,
            "theoretical_current_stock": theoretical_current_stock,
            "amount_per_pu": row_amount_per_pu(model, entry),
            "harvesting_crate": (
                entry.harvesting_crate.id
                if model == "harvest" and entry.harvesting_crate
                else None
            ),
            "harvesting_crate_name": (
                entry.harvesting_crate.short_name
                if model == "harvest" and entry.harvesting_crate
                else None
            ),
            "seller": (
                entry.seller.id if model == "purchase" and entry.seller else None
            ),
            "seller_name": (
                entry.seller.contact.name
                if model == "purchase" and entry.seller
                else None
            ),
            "price_per_unit": (
                entry.price_per_unit
                if model == "purchase" and entry.price_per_unit
                else None
            ),
            # A purchase's is filled in by ``add_organic_status``.
            "organic_status": None,
            **storage_fields,
            "note": theoretical_note or entry.note or "",
        }

        if model == "harvest" and harvest_sums:
            (
                theoretical_sum_share,
                theoretical_sum_order,
                additional_sum_share,
                additional_sum_order,
            ) = harvest_sums
            result_entry.update(
                {
                    f"theoretical_{field_prefix}_amount_share_content": theoretical_sum_share,
                    f"theoretical_{field_prefix}_amount_order_content": theoretical_sum_order,
                    f"additional_theoretical_{field_prefix}_amount_share_content": additional_sum_share,
                    f"additional_theoretical_{field_prefix}_amount_order_content": additional_sum_order,
                    "theoretical_current_stock_share_content": theoretical_current_stock_share_content,
                    "theoretical_current_stock_order_content": theoretical_current_stock_order_content,
                    "is_finalized": entry.is_finalized,
                }
            )

        return result_entry

    @staticmethod
    def get_summary(
        year: int,
        delivery_week: int,
        model: ModelType,
        day_number: int | None = None,
        is_past: bool = False,
        single_id: str | None = None,
        seller: str | None = None,
        is_preparation_lists: bool = False,
    ) -> list[dict[str, Any]]:
        """
        Get the summaries grouped by share article, unit, size, day and storage.

        Args:
            year: Delivery year
            delivery_week: Delivery week number
            model: Type of data to retrieve
            day_number: Specific delivery day_number (optional)
            is_past: Whether to include past data
            single_id: Filter to single entry ID
            seller: Keep this seller's rows (purchase only); a row's plan is
                decided across all suppliers of its slot first
            is_preparation_lists: Filter by short-term storage

        Returns:
            List of grouped summary records
        """
        # Check for short-term storage requirement
        if (
            is_preparation_lists
            and not DocumentationSummaryService._get_short_term_storage()
        ):
            return []

        # Build base filter
        base_filter = DocumentationSummaryService._build_base_filter(
            year, delivery_week, day_number, is_preparation_lists
        )

        # Get managers
        managers = DocumentationSummaryService._get_managers(model, is_past)

        # Fetch data
        (
            theoretical_data,
            additional_data,
            actual_data,
        ) = DocumentationSummaryService._fetch_entry_querysets(
            managers, base_filter, single_id, model
        )

        # Check if we have any data
        if not actual_data.exists():
            return []

        # Get theoretical stock map
        theoretical_stock_map = DocumentationSummaryService._get_theoretical_stock_map(
            model, year, delivery_week, day_number, single_id, managers["actual"]
        )

        # Group entries
        grouped_data = DocumentationSummaryService._group_entries(
            theoretical_data, additional_data, actual_data
        )

        # Build result
        result = []
        for (
            share_article_id,
            unit,
            size,
            _day,
            storage_id,
        ), data in grouped_data.items():
            forecast_info = DocumentationSummaryService._get_forecast_fields(
                data["theoretical_entries"]
            )

            # The slot's note, which a save writes to all its plans: every row
            # of the slot shows it, whichever of the plans the row shows.
            theoretical_note = ""
            for theoretical_entry in data["theoretical_entries"]:
                if theoretical_entry.note:
                    theoretical_note = theoretical_entry.note
                    break
            if not theoretical_note:
                for additional_entry in data["additional_entries"]:
                    if additional_entry.note:
                        theoretical_note = additional_entry.note
                        break

            # Process actual entries, each with the plans its row shows
            for entry, theoretical_entries, additional_entries in rows_with_their_plans(
                model, data
            ):
                (
                    theoretical_sum,
                    additional_sum,
                    theoretical_sum_share,
                    theoretical_sum_order,
                    additional_sum_share,
                    additional_sum_order,
                ) = DocumentationSummaryService._calculate_sums(
                    theoretical_entries, additional_entries, model
                )
                (
                    theoretical_current_stock,
                    theoretical_current_stock_share,
                    theoretical_current_stock_order,
                ) = calculate_theoretical_stock(
                    (share_article_id, unit, size, storage_id),
                    theoretical_stock_map,
                    theoretical_sum_share=theoretical_sum_share or 0,
                )

                harvest_sums = None
                if model == "harvest":
                    harvest_sums = (
                        theoretical_sum_share or 0,
                        theoretical_sum_order or 0,
                        additional_sum_share or 0,
                        additional_sum_order or 0,
                    )

                result_entry = DocumentationSummaryService._build_result_entry(
                    entry=entry,
                    model=model,
                    share_article_id=share_article_id,
                    unit=unit,
                    size=size,
                    theoretical_sum=theoretical_sum,
                    additional_sum=additional_sum,
                    theoretical_id=(
                        theoretical_entries[0].id if theoretical_entries else None
                    ),
                    additional_id=(
                        additional_entries[0].id if additional_entries else None
                    ),
                    forecast_info=forecast_info,
                    theoretical_current_stock=theoretical_current_stock,
                    harvest_sums=harvest_sums,
                    theoretical_current_stock_share_content=theoretical_current_stock_share,
                    theoretical_current_stock_order_content=theoretical_current_stock_order,
                    theoretical_note=theoretical_note,
                )
                result.append(result_entry)

        add_organic_status(model, result, grouped_data.values())
        result = requested_purchase_rows(
            model, result, seller=seller, single_id=single_id
        )
        return sort_share_articles(result)

    @staticmethod
    @transaction.atomic
    def _bulk_set_actual(
        items: list[dict[str, Any]],
        *,
        model: type,
        amount_key: str,
        unit_key: str,
        size_key: str,
        slot_fn: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> list[Any]:
        """Shared core of the bulk "set as expected" actions: fill and return the
        actual Harvest/Purchase row per item and (re)create its movement. A row
        that has another amount by now, a 0 included, refuses the whole request.

        The theoretical objects are deliberately NOT touched: they are
        short-term-locked (``RequiresShortTermStorageMixin``) and the office's
        storage picker offers that storage only, so nothing needs relocating.

        ``slot_fn`` resolves the rest of the row's key: harvests carry their own
        ``day_number``; purchases are always on ``PURCHASE_DAY`` (matching the
        ``TheoreticalPurchase``), and on the selected row's seller.
        """
        if not items:
            return []

        # Two overlapping calls take the rows in one sorted order, or they could
        # deadlock. The stock locks of all rows follow after the last row and
        # before the first movement, because a single edit and the planner's
        # placeholders also take the row before its stock locks.
        items = sorted(
            items,
            key=lambda item: (
                str(item.get("id") or ""),
                item.get(unit_key) or "",
                item.get(size_key) or "",
                str(item.get("storage") or ""),
            ),
        )

        # Batch-fetch all referenced storages to avoid N+1.
        storage_ids = {item["storage"] for item in items if item.get("storage")}
        storages_by_id = {s.id: s for s in Storage.objects.filter(id__in=storage_ids)}
        if storage_ids - storages_by_id.keys():
            raise StorageNotFound("Storage not found.")

        instances: list[Any] = []
        for item in items:
            amount = item.get(amount_key)
            slot = {
                "year": item.get("year"),
                "delivery_week": item.get("delivery_week"),
                **slot_fn(item),
                "share_article_id": item.get("id"),
                "unit": item.get(unit_key),
                "size": item.get(size_key),
                "storage": storages_by_id[item["storage"]],
            }
            rows = model.objects.select_for_update()
            # An empty row first: without a seller sent, the slot can hold several.
            emptiest_first = (F("amount").asc(nulls_first=True), "pk")
            instance = rows.filter(**slot).order_by(*emptiest_first).first()
            if instance is None:
                instance, _ = rows.get_or_create(**slot, defaults={"amount": amount})
            if instance.amount != amount:
                # A row sent twice in one request counts with its last amount.
                if instance.amount is not None and instance not in instances:
                    raise DocumentedAmountDiffers(article=instance.share_article.name)
                instance.amount = amount
                instance.save(update_fields=["amount"])
            instances.append(instance)

        GenericDocumentationService.lock_stock(instances)
        for instance in instances:
            # Delete-then-recreate: a row that already has its movement would
            # count twice in the stock with a second one.
            GenericDocumentationService._upsert_movement(instance)
        return instances

    @staticmethod
    def bulk_set_as_expected(data: dict[str, Any]) -> None:
        """Record theoretical/expected HARVEST as actual harvest for the
        selected items (upsert + movement). No-op when ``selectedData`` is
        empty; the calling viewset owns the 204."""
        DocumentationSummaryService._bulk_set_actual(
            data.get("selectedData", []),
            model=Harvest,
            amount_key="theoretical_harvest_amount",
            unit_key="theoretical_harvest_unit",
            size_key="theoretical_harvest_size",
            slot_fn=lambda item: {"day_number": item.get("day_number")},
        )

    @staticmethod
    def bulk_set_purchase_as_expected(data: dict[str, Any]) -> list[Purchase]:
        """Record theoretical/expected PURCHASE as actual purchase for the
        selected items (upsert + movement), on ``PURCHASE_DAY`` (matching the
        ``TheoreticalPurchase``) and on the selected row's seller; where the
        client sends none, on the slot's emptiest row. Returns the booked
        rows, none for an empty ``selectedData``."""
        return DocumentationSummaryService._bulk_set_actual(
            data.get("selectedData", []),
            model=Purchase,
            amount_key="theoretical_purchase_amount",
            unit_key="theoretical_purchase_unit",
            size_key="theoretical_purchase_size",
            slot_fn=lambda item: {
                "day_number": PURCHASE_DAY,
                **({"seller": item["seller"]} if "seller" in item else {}),
            },
        )

    @staticmethod
    @transaction.atomic
    def add_additional_theoretical_amount(
        data: dict[str, Any], model: ModelType
    ) -> Any:
        """Create an additional theoretical entry and its movement."""

        model_key = model.lower()
        models = DocumentationSummaryService.MODEL_MAPPING[model_key]
        share_article = ShareArticle.objects.get(id=data.get("share_article"))
        short_term_storage = DocumentationSummaryService._get_short_term_storage()

        common_fields = {
            "year": data.get("year"),
            "delivery_week": data.get("delivery_week"),
            "day_number": (
                data.get("day_number") if model_key != "purchase" else PURCHASE_DAY
            ),
            "share_article": share_article,
            "unit": data.get("unit"),
            "size": data.get("size"),
            "storage": short_term_storage,
        }

        # Purchase rows are uniquely identified per seller; without this the
        # additional row and the placeholder Purchase would be created with
        # seller=None even though the request supplied one.
        if model_key == "purchase":
            seller_id = data.get("seller")
            common_fields["seller"] = (
                get_or_404(Reseller, seller_id, "Seller", error_cls=ResellerNotFound)
                if seller_id
                else None
            )

        fk_field = DocumentationSummaryService._ADDITIONAL_FK_FIELD[model_key]
        movement_type = DocumentationSummaryService._MOVEMENT_TYPE[model_key]

        DocumentationSummaryService._upsert_additional_and_movement(
            models=models,
            common_fields=common_fields,
            data=data,
            model_key=model_key,
            share_article=share_article,
            storage=short_term_storage,
            fk_field=fk_field,
            movement_type=movement_type,
            partial=False,
        )

        # Save note on all theoretical entries for this grouping (after the
        # upsert so freshly created additional rows also receive it).
        DocumentationSummaryService._propagate_note(
            models, common_fields, data.get("note")
        )

        # The slot's actual row; a documented one keeps its own fields.
        instance = DocumentationSummaryService._get_or_create_actual_instance(
            models["actual"], common_fields
        )
        if instance.amount is not None:
            return instance
        DocumentationSummaryService._update_model_specific_fields(instance, data, model)
        instance.save()
        return instance

    @staticmethod
    def _sync_additional_movement(
        additional_entry: Any,
        amount: Any,
        common_fields: dict[str, Any],
        share_article: Any,
        storage: Any,
        fk_field: str,
        movement_type: str,
    ) -> None:
        """Sync the movements of an additional theoretical entry. A harvest or
        purchase adds to ``storage``; a wash or clean moves from long-term into
        ``storage`` as a planned one does, covered or not, and without both
        storages moves nothing. A negative amount moves the other way."""
        from .snapshot_service import SnapshotService
        from .theoretical_objects import recalculate_actual_corrections

        old_movements = list(
            MovementShareArticle.objects.filter(**{fk_field: additional_entry})
        )
        MovementShareArticle.objects.filter(**{fk_field: additional_entry}).delete()

        new_movements: list[MovementShareArticle] = []
        # Compared as a Decimal: ``int()`` would drop a fractional amount.
        quantity = Decimal(str(amount or 0))
        if quantity != 0:
            legs: list[tuple[Any, Decimal]] = [(storage, quantity)]
            if movement_type in (MovementTypeOptions.WASH, MovementTypeOptions.CLEAN):
                long_term = Storage.long_term_harvest()
                both = long_term is not None and storage is not None
                legs = [(long_term, -quantity), (storage, quantity)] if both else []
            date = make_noon_datetime(
                common_fields["year"],
                common_fields["delivery_week"],
                GenericDocumentationService.movement_day_number(
                    common_fields["day_number"], movement_type
                ),
            )
            new_movements = [
                MovementShareArticle.objects.create(
                    date=date,
                    movement_type=movement_type,
                    **{fk_field: additional_entry},
                    share_article=share_article,
                    unit=common_fields["unit"],
                    size=common_fields["size"],
                    amount=leg_amount,
                    storage=leg_storage,
                    is_theoretical=True,
                )
                for leg_storage, leg_amount in legs
            ]

        affected = old_movements + new_movements
        if affected:
            # Re-net first, then one cascade: the theoretical_sum locks the
            # re-net takes come before the current_balance locks of a cascade.
            corrected: list[MovementShareArticle] = []
            recalculate_actual_corrections(
                affected, {movement_type}, collect_movements=corrected
            )
            SnapshotService.cascade_for_movements([*affected, *corrected])

    @staticmethod
    def _upsert_additional_and_movement(
        *,
        models: dict[str, Any],
        common_fields: dict[str, Any],
        data: dict[str, Any],
        model_key: str,
        share_article: Any,
        storage: Any,
        fk_field: str,
        movement_type: str,
        partial: bool,
    ) -> None:
        """Upsert the additional-theoretical row(s) for this grouping that
        ``additional_writes`` names and resync their movement(s), unless one of
        a day before today would change. ``share_article``/``storage`` are the
        movement dimensions — the caller passes them from the request payload
        (add) or the existing instance (update)."""
        writes = additional_writes(data, model_key, partial=partial)
        refuse_past_day_change(models["additional"], common_fields, writes, model_key)
        for amount, flags in writes:
            additional_entry, _ = models["additional"].objects.update_or_create(
                **common_fields, **(flags or {}), defaults={"amount": amount}
            )
            DocumentationSummaryService._sync_additional_movement(
                additional_entry,
                amount,
                common_fields,
                share_article,
                storage,
                fk_field,
                movement_type,
            )

    @staticmethod
    def _propagate_note(
        models: dict[str, Any], common_fields: dict[str, Any], note: Any
    ) -> None:
        """Write ``note`` onto every theoretical + additional row of this
        (year, week, day, article, unit, size) grouping. Storage/seller-blind so
        the whole grouping shares the office's note; no-op when ``note`` is None
        or an order line's, which stays on that line's rows.
        """
        if note is None:
            return
        slot = {field: common_fields[field] for field in SLOT_FIELDS}
        if is_order_line_note(models["theoretical"], slot, note):
            return
        models["theoretical"].objects.filter(**slot).update(note=note)
        models["additional"].objects.filter(**slot).update(note=note)

    @staticmethod
    def _get_or_create_actual_instance(
        actual_model: Any, common_fields: dict[str, Any]
    ) -> Any:
        """The slot's empty row, or a purchase's documented one; else a new one."""
        rows = actual_model.objects.filter(**common_fields)
        if actual_model is not Purchase:
            rows = rows.filter(amount__isnull=True)
        return rows.first() or actual_model.objects.create(**common_fields, amount=None)

    @staticmethod
    def _update_model_specific_fields(
        instance: Any, data: dict[str, Any], model: ModelType
    ) -> None:
        """Update the model's own fields that ``data`` names."""
        if model in ["harvest", "purchase"] and "amount_per_pu" in data:
            instance.amount_per_pu = data["amount_per_pu"] or 0

        if model == "harvest" and "harvesting_crate" in data:
            harvesting_crate = data["harvesting_crate"]
            instance.harvesting_crate = (
                Crate.objects.get(id=harvesting_crate) if harvesting_crate else None
            )

    @staticmethod
    @transaction.atomic
    def update_additional_theoretical_amount(
        data: dict[str, Any], pk: int, model: ModelType
    ) -> Any:
        """Update an additional theoretical entry and its movement."""
        model_key = model.lower()
        models = DocumentationSummaryService.MODEL_MAPPING[model_key]

        instance = models["actual"].objects.get(id=pk)

        common_fields = {
            "year": instance.year,
            "delivery_week": instance.delivery_week,
            "day_number": instance.day_number,
            "share_article": instance.share_article,
            "unit": instance.unit,
            "size": instance.size,
            "storage": instance.storage,
        }
        if model_key == "purchase":
            # AdditionalTheoreticalPurchase is identified per seller; the upsert
            # lookup below must include it (mirroring add_additional_theoretical_
            # amount), else a seller-blind update_or_create mutates the wrong
            # seller's row or raises MultipleObjectsReturned across sellers.
            common_fields["seller"] = instance.seller

        DocumentationSummaryService._update_model_specific_fields(instance, data, model)
        instance.save()

        # Save note on all theoretical entries for this grouping (before the
        # upsert, preserving the update path's ordering).
        DocumentationSummaryService._propagate_note(
            models, common_fields, data.get("note")
        )

        fk_field = DocumentationSummaryService._ADDITIONAL_FK_FIELD[model_key]
        movement_type = DocumentationSummaryService._MOVEMENT_TYPE[model_key]

        DocumentationSummaryService._upsert_additional_and_movement(
            models=models,
            common_fields=common_fields,
            data=data,
            model_key=model_key,
            share_article=instance.share_article,
            storage=instance.storage,
            fk_field=fk_field,
            movement_type=movement_type,
            partial=True,
        )
        if model_key == "purchase":
            # Re-derive the purchase's own movement too, so it is dated and
            # netted with the additional amount just written.
            GenericDocumentationService._upsert_movement(instance)

        return instance
