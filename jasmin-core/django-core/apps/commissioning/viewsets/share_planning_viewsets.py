from __future__ import annotations

import csv
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import F, QuerySet
from django.http import StreamingHttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsOffice, IsStaff, RolePermissionsMixin
from apps.shared.csv_safety import CsvEchoBuffer, escape_csv_row
from apps.shared.iso_week_filters import iso_week_window_for_dates
from apps.shared.request_utils import auth_user
from core.serializers import ErrorResponseSerializer

from ..errors import ShareArticleNotFound
from ..models import Share, ShareArticle, ShareContent, ShareTypeVariation
from ..schemas import EXPORT_DATE_RANGE_PARAMETERS, catalogue_param
from ..serializers import (
    DefaultShareContentRequestSerializer,
    DefaultShareContentResponseSerializer,
    ShareBulkDayUpdateRequestSerializer,
    ShareContentSerializer,
    ShareDayPlanningRowSerializer,
    ShareSerializer,
)
from ..services import DefaultShareContentService, SharesDayChangeService
from ..services.planning_subscriber_counts import subscriber_counts_for_planning
from ..services.target_weights import target_weight_in_row_week, target_weights_for
from ..utils.composite_id_utils import parse_slot_id
from ..utils.iso_week_utils import week_day_to_date
from ..utils.lookup import get_or_404
from ..utils.query_params import validate_query_params
from ..utils.size_label import csv_size_label
from ..utils.weight import mean_weight, quantize_weight
from .base_viewsets import BaseArchivableViewSet


class ShareContentViewSet(BaseArchivableViewSet):
    write_permission = IsOffice
    serializer_class = ShareContentSerializer
    queryset = ShareContent.objects.filter(is_finalized=True)

    def scope_queryset(self, queryset: QuerySet) -> QuerySet:
        # A permanent scope, not a list filter: every action, detail routes included.
        return queryset.filter(is_finalized=True)

    def perform_create(self, serializer):
        from ..services.recompute import recompute_shares

        with transaction.atomic():
            # Authorship is read-only on the serializer — stamp it here.
            instance = serializer.save(created_by=auth_user(self.request))
            recompute_shares([instance.share_id])

    def perform_update(self, serializer):
        from ..services.recompute import recompute_shares

        with transaction.atomic():
            instance = serializer.save()
            recompute_shares([instance.share_id])

    def perform_destroy(self, instance):
        from ..models import MovementShareArticle
        from ..services.recompute import recompute_shares
        from ..services.snapshot_service import SnapshotService
        from ..services.theoretical_objects import recalculate_actual_corrections

        share_id = instance.share_id
        with transaction.atomic():
            # instance.delete() cascade-removes this row's SHARECONTENT movements
            # AND its theoretical HARVEST/PURCHASE/WASH/CLEAN movements (those
            # carry share_content=NULL, reached via their Theoretical* parent's
            # share_content link). recompute_for_shares only re-cascades the
            # SURVIVING ShareContents, so a storage this row UNIQUELY fed would
            # keep a stale snapshot AND a stale actual correction (entity total !=
            # counted). Capture BOTH halves before the delete, then re-derive
            # corrections + cascade once, over the rebuild's movements too: the
            # theoretical_sum locks come before the current_balance ones, as in
            # every other path.
            deleted_movements = list(
                MovementShareArticle.objects.for_share_contents(instance)
            )
            instance.delete()
            deferred_movements = list(deleted_movements)
            recompute_shares([share_id], collect_movements=deferred_movements)
            recalculate_actual_corrections(
                deleted_movements, collect_movements=deferred_movements
            )
            SnapshotService.cascade_for_movements(deferred_movements)


class ShareViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    read_permission = IsStaff
    write_permission = IsOffice
    # Read-only GETs. ``export_csv`` (the share-weights CSV) is bulk operational
    # data, not personal data, so this viewset's ``read_permission`` covers it.
    read_actions = frozenset({"get_days", "export_csv"})
    serializer_class = ShareSerializer
    # Recompute and the delivery services build and remove shares (no POST/DELETE).
    http_method_names = ["get", "put", "patch", "head", "options"]

    @extend_schema(
        parameters=[
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
            catalogue_param("delivery_day", required=False),
            catalogue_param("share_type", required=False),
            catalogue_param("share_type_variation"),
            catalogue_param(
                "is_packed_bulk",
                description="Only the shares of the variations packed loose "
                "(true) or pre-packed (false).",
            ),
            catalogue_param(
                "physical", description="Only the shares of physical variations."
            ),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[Share]:
        queryset = Share.objects.all()
        params = validate_query_params(
            self.request,
            optional=[
                "year",
                "delivery_week",
                "delivery_day",
                "share_type",
                "share_type_variation",
                "is_packed_bulk",
                "physical",
            ],
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        delivery_day = params["delivery_day"]
        share_type = params["share_type"]
        share_type_variation = params["share_type_variation"]

        if year is not None:
            queryset = queryset.filter(year=year)
        if delivery_week is not None:
            queryset = queryset.filter(delivery_week=delivery_week)
        if delivery_day is not None:
            queryset = queryset.filter(delivery_day=delivery_day)
        if share_type is not None:
            queryset = queryset.filter(share_type_variation__share_type=share_type)
        if share_type_variation is not None:
            queryset = queryset.filter(share_type_variation=share_type_variation)
        if params["is_packed_bulk"] is not None:
            queryset = queryset.filter(
                share_type_variation__is_packed_bulk=params["is_packed_bulk"]
            )
        # As on the variation list, only an explicit true filters.
        if params["physical"]:
            queryset = queryset.filter(
                share_type_variation__variation_type=ShareTypeVariation.VariationType.PHYSICAL
            )

        queryset = queryset.annotate(
            delivery_day_number=F("delivery_day__day_number"),
            share_type_id=F("share_type_variation__share_type"),
            share_type_name=F("share_type_variation__share_type__name"),
            share_type_variation_size=F("share_type_variation__size"),
            share_type_variation_size_name=F("share_type_variation__size_name"),
            share_type_variation_target_weight=target_weight_in_row_week(
                "share_type_variation", "year", "delivery_week"
            ),
        )
        # Order by ``sort_order`` on the underlying variation so the share
        # weights (and any other consumer of the shares list) match the
        # office's configured display order. ``id`` is the final tiebreaker
        # for stability when ``sort_order`` ties.
        queryset = queryset.order_by(
            "share_type_variation__sort_order",
            "id",
        )
        return queryset

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("day_number", required=False),
        ],
        responses={
            200: ShareDayPlanningRowSerializer(many=True),
            400: ErrorResponseSerializer,
        },
        description="Get day-level planning data for shares in a given week.",
    )
    @action(detail=False, methods=["get"])
    def get_days(self, request: Request, filter_day: int | None = None) -> Response:
        params = validate_query_params(
            request, required=["year", "delivery_week"], optional=["day_number"]
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        delivery_day = params["day_number"]

        days_to_process = [delivery_day] if delivery_day is not None else list(range(7))
        if filter_day is not None:
            days_to_process = [int(filter_day)]

        # One windowed query for every requested weekday (with delivery_day
        # select_related so _build_day_data doesn't lazy-load it per row),
        # instead of a query per day + a lazy FK load each. Index by day_number,
        # keeping the first share per day (Share is one-per (year, week, day)).
        shares_by_day: dict[int, Share] = {}
        for share in (
            Share.objects.filter(
                year=year,
                delivery_week=delivery_week,
                delivery_day__day_number__in=days_to_process,
            )
            .select_related("delivery_day")
            .order_by("id")
        ):
            shares_by_day.setdefault(share.delivery_day.day_number, share)

        result = []
        for day_number in days_to_process:
            share = shares_by_day.get(day_number)
            if share is not None:
                result.append(_build_day_data(share, day_number))

        return Response(result)

    @extend_schema(
        # The body carries the editable day-level fields (any subset); the
        # service merges only the keys present.
        request=ShareBulkDayUpdateRequestSerializer,
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("day_number", required=False),
            catalogue_param(
                "force",
                required=False,
                description="Apply the change even when the week is in the past.",
            ),
        ],
        responses={
            200: ShareDayPlanningRowSerializer(many=True),
            # Missing year / delivery_week query params.
            400: ErrorResponseSerializer,
            # ``PastWeekError`` — week already past/current and force not set.
            409: ErrorResponseSerializer,
        },
        description=(
            "Bulk update day-level fields on shares for a given week. "
            "If harvesting/packing/washing/cleaning_day changes, the "
            "linked theoretical objects and movements are recreated."
        ),
    )
    @action(detail=False, methods=["put"])
    def bulk_update(self, request: Request) -> Response:
        params = validate_query_params(
            request,
            required=["year", "delivery_week"],
            optional=["day_number", "force"],
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        delivery_day = params["day_number"]
        force = params["force"]

        # The service assigns each value straight to a ``Share`` weekday column,
        # so the body has to be coerced and bounded first: "abc" would reach the
        # ORM as a ValueError (not a DataError the handler maps to a 400), and a
        # day outside Monday..Sunday would only be refused by Postgres.
        payload = ShareBulkDayUpdateRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        # ``PastWeekError`` (409) propagates to the exception handler.
        SharesDayChangeService.apply(
            year=year,
            delivery_week=delivery_week,
            day_number=delivery_day,
            data=payload.validated_data,
            force=force,
        )

        return self.get_days(request, filter_day=delivery_day)

    @extend_schema(
        description="Export share weight averages as CSV for a date range, grouped by week.",
        parameters=EXPORT_DATE_RANGE_PARAMETERS,
        responses={
            (200, "text/csv"): OpenApiTypes.BINARY,
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["get"])
    def export_csv(self, request: Request) -> StreamingHttpResponse:
        params = validate_query_params(request, required=["date_from", "date_to"])
        start = params["date_from"]
        end = params["date_to"]

        # Narrow to the (ISO year, ISO week) window in SQL: Share.year /
        # delivery_week are ISO (week_day_to_date reads them as ISO), so the
        # window is a safe superset of the exact day-level filter applied
        # below.
        shares = (
            Share.objects.select_related(
                "share_type_variation__share_type",
            )
            .filter(iso_week_window_for_dates(start, end))
            .order_by("year", "delivery_week")
        )

        # Filter to exact week range
        filtered = []
        for share in shares:
            try:
                week_start = week_day_to_date(share.year, share.delivery_week, 0)
                if start <= week_start <= end:
                    filtered.append(share)
            except ValueError:
                continue

        # Collect all unique variations (sorted), keyed on the size, as two sizes
        # may share a name. The header and the "Soll" row show a size's name and
        # target weight in the last week of the range it was delivered in:
        # ``filtered`` runs week by week, so the last share of a size wins.
        target_weights = target_weights_for(
            share.share_type_variation_id for share in filtered
        )
        variations: dict[str, dict] = {}
        for share in filtered:
            variation = share.share_type_variation
            key = f"{variation.share_type.name} {variation.size}"
            variations[key] = {
                "label": f"{variation.share_type.name} {csv_size_label(variation)}",
                # Kept as Decimal (it's a DecimalField) and quantized by the
                # CSV formatter; a float cast would introduce binary
                # floating-point drift.
                "target": target_weights.on(
                    variation.pk, week_day_to_date(share.year, share.delivery_week, 0)
                ),
            }

        sorted_variations = sorted(variations.keys())

        # Collect all unique weeks (sorted)
        weeks: list[tuple[int, int]] = sorted(
            {(share.year, share.delivery_week) for share in filtered}
        )

        # Build averages: (year, week, variation_key) -> avg
        average_weights_by_week_and_variation: dict[
            tuple[int, int, str], list[Decimal]
        ] = {}
        for share in filtered:
            variation = share.share_type_variation
            key = f"{variation.share_type.name} {variation.size}"
            share_weight = mean_weight(
                [share.weight1, share.weight2, share.weight3, share.weight4]
            )
            if share_weight is not None:
                average_weights_by_week_and_variation.setdefault(
                    (share.year, share.delivery_week, key), []
                ).append(share_weight)

        from ..utils.csv_format import get_csv_dialect

        dialect = get_csv_dialect()
        writer = csv.writer(CsvEchoBuffer(), delimiter=dialect.delimiter)

        # ``variations``, ``weeks`` and ``average_weights_by_week_and_variation``
        # are already materialized above, so the generator streams the output
        # rows without touching the DB after the view returns.
        def rows() -> Iterator[str]:
            yield "\ufeff"  # BOM first so Excel opens UTF-8 correctly.

            # Header: KW | Variation1 | Variation2 | ...
            labels = [variations[variation]["label"] for variation in sorted_variations]
            header = ["KW", *labels]
            yield writer.writerow(escape_csv_row(header))

            # Target weight row
            target_row = ["Soll"]
            for variation in sorted_variations:
                target_weight = variations[variation]["target"]
                target_row.append(
                    dialect.format(quantize_weight(target_weight))
                    if target_weight
                    else ""
                )
            yield writer.writerow(escape_csv_row(target_row))

            # Data rows per week
            for year, week in weeks:
                row = [f"KW {week}/{year}"]
                for variation in sorted_variations:
                    overall = mean_weight(
                        average_weights_by_week_and_variation.get(
                            (year, week, variation), []
                        )
                    )
                    if overall is not None:
                        row.append(dialect.format(quantize_weight(overall)))
                    else:
                        row.append("")
                yield writer.writerow(escape_csv_row(row))

        response = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
        filename = f"anteilsgewichte_{start.isoformat()}_{end.isoformat()}"
        response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
        return response


# Composite id schema for a default-share-content slot:
# ``{year}_{share_article}_{unit}_{size}_{share_option}`` (see ``parse_slot_id``).
_DEFAULT_SHARE_CONTENT_ID_FIELDS: list[tuple[str, Any]] = [
    ("year", int),
    ("share_article", str),
    ("unit", str),
    ("size", str),
]
_COMPOSITE_ID_PARAMETER = OpenApiParameter(
    name="composite_id", location=OpenApiParameter.PATH, type=str
)


class DefaultShareContentViewSet(RolePermissionsMixin, viewsets.ViewSet):
    read_permission = IsStaff
    write_permission = IsOffice
    # Read-only GETs. Only reachable from office pages today; naming them makes
    # ``read_permission = IsStaff`` mean what it says.
    read_actions = frozenset({"bulk_list", "subscriber_counts"})
    # Pure ViewSet — every @action below has its own @extend_schema.
    # This placeholder silences spectacular's class-level "unable to
    # guess serializer" warning without affecting the actual schema.
    serializer_class = DefaultShareContentResponseSerializer

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("share_option", required=True),
        ],
        description=(
            "List default share content grouped by article/unit/size. Both "
            "parameters are required: the rows are the planning slots of one "
            "year and one share option, so an unscoped call could only answer "
            "with an empty list."
        ),
        responses={
            200: DefaultShareContentResponseSerializer(many=True),
            # Missing or non-integer ``year`` / missing ``share_option``.
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["get"])
    def bulk_list(self, request: Request) -> Response:
        params = validate_query_params(request, required=["year", "share_option"])
        results = DefaultShareContentService.get_default_share_content_list(
            params["year"], share_option=params["share_option"]
        )
        return Response(results, status=status.HTTP_200_OK)

    @extend_schema(
        parameters=[
            catalogue_param(
                "year",
                required=False,
                description=(
                    "Accepted and ignored: the counts are a snapshot at today's date."
                ),
            ),
            catalogue_param("share_option"),
        ],
        description=(
            "Active-subscriber snapshot per physical share_type_variation of the "
            "share option, keyed by variation id — the same count the forward "
            "``needed_amount`` uses. Read-only; drives the reverse "
            "'total → per-share' planning suggestion (the split math runs "
            "client-side)."
        ),
        responses={
            200: OpenApiResponse(
                description=(
                    "Map of share_type_variation id → active-subscriber count "
                    "(string; direct + virtual subscriptions resolved onto the "
                    "physical variation, snapshot at today's date)."
                ),
                response={
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "example": {
                        "small-variation-id": "40",
                        "medium-variation-id": "60",
                        "large-variation-id": "20",
                    },
                },
            ),
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["get"], url_path="subscriber_counts")
    def subscriber_counts(self, request: Request) -> Response:
        params = validate_query_params(request, optional=["year", "share_option"])
        counts = subscriber_counts_for_planning(params["share_option"])
        return Response(counts, status=status.HTTP_200_OK)

    @extend_schema(
        description="Create default share content entries.",
        request=DefaultShareContentRequestSerializer,
        responses={
            200: DefaultShareContentResponseSerializer,
            # ``ShareArticleNotFound`` — collection POST, no auto-404.
            404: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["post"])
    def bulk_create(self, request: Request) -> Response:
        serializer = DefaultShareContentRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        # ``validated`` carries the dynamic ``amount_<variation_id>`` cells:
        # ``DynamicAmountKeysMixin`` validates and merges them back in, so the
        # service reads the amounts straight from the validated payload.
        DefaultShareContentService.create_default_share_content(validated)

        result_data = DefaultShareContentService.get_default_share_content(
            validated.get("year"),
            validated.get("share_article"),
            validated.get("unit"),
            validated.get("size"),
            share_option=validated.get("share_option"),
        )

        return Response(result_data, status=status.HTTP_200_OK)

    @extend_schema(
        description=(
            "Update a SINGLE default-share-content slot. Despite the "
            "``bulk_update`` route name this is not a bulk operation: each "
            "call rewrites exactly one composite slot identified by "
            "``year_shareArticleId_unit_size_shareOption``."
        ),
        parameters=[_COMPOSITE_ID_PARAMETER],
        request=DefaultShareContentRequestSerializer,
        responses={200: DefaultShareContentResponseSerializer},
    )
    @action(
        detail=False,
        methods=["put", "patch"],
        url_path="bulk_update/(?P<composite_id>[^/.]+)",
    )
    def bulk_update(
        self, request: Request, composite_id: str | None = None
    ) -> Response:
        """Update ONE ``(year, share_article, unit, size, share_option)`` slot.

        Not a bulk endpoint — the ``bulk_update`` route name is historical.
        The composite id pins a single slot; the body carries the new
        per-variation amounts for that slot.
        """
        parsed = parse_slot_id(
            composite_id,
            fields=_DEFAULT_SHARE_CONTENT_ID_FIELDS,
            code="default_share_content.invalid_composite_id",
        )
        year = parsed["year"]
        share_article_id = parsed["share_article"]
        unit = parsed["unit"]
        size = parsed["size"]

        data = request.data.copy()
        data["share_article"] = share_article_id
        data["year"] = year
        data["unit"] = unit
        data["size"] = size

        # ``partial=True``: the composite id already supplies the slot identity,
        # so a PATCH body needn't repeat every required field. ``validated_data``
        # carries the dynamic ``amount_<variation_id>`` cells (merged by
        # ``DynamicAmountKeysMixin``) alongside the injected slot fields.
        serializer = DefaultShareContentRequestSerializer(data=data, partial=True)
        serializer.is_valid(raise_exception=True)

        DefaultShareContentService.update_default_share_content(
            year,
            share_article_id,
            serializer.validated_data,
            share_option=parsed["share_option"],
        )

        result_data = DefaultShareContentService.get_default_share_content(
            year, share_article_id, unit, size, share_option=parsed["share_option"]
        )
        return Response(result_data, status=status.HTTP_200_OK)

    @extend_schema(
        description=(
            "Delete a SINGLE default-share-content slot. Despite the "
            "``bulk_delete`` route name this is not a bulk operation: each "
            "call targets exactly one composite slot identified by "
            "``year_shareArticleId_unit_size_shareOption`` (``deleted_count`` "
            "counts the per-variation rows composing that slot)."
        ),
        parameters=[_COMPOSITE_ID_PARAMETER],
        responses={
            200: inline_serializer(
                name="DefaultShareContentBulkDeleteResponse",
                fields={
                    "message": drf_serializers.CharField(),
                    "deleted_count": drf_serializers.IntegerField(),
                },
            ),
            # ``CommissioningError`` — missing/malformed composite ID
            # (DELETE has no request body, so no auto-400).
            400: ErrorResponseSerializer,
            # ``ShareArticleNotFound``.
            404: ErrorResponseSerializer,
        },
    )
    @action(
        detail=False,
        methods=["delete"],
        url_path="bulk_delete/(?P<composite_id>[^/.]+)",
    )
    def bulk_delete(
        self, request: Request, composite_id: str | None = None
    ) -> Response:
        """Delete ONE ``(year, share_article, unit, size, share_option)`` slot.

        Not a bulk endpoint — the ``bulk_delete`` route name is historical.
        The composite id pins a single slot; the service removes every
        per-variation row composing it (hence ``deleted_count``) and
        cascades to the future ShareContent the slot materialised.
        """
        parsed = parse_slot_id(
            composite_id,
            fields=_DEFAULT_SHARE_CONTENT_ID_FIELDS,
            code="default_share_content.invalid_composite_id",
        )
        year = parsed["year"]
        share_article_id = parsed["share_article"]
        unit = parsed["unit"]
        size = parsed["size"]
        share_article = get_or_404(
            ShareArticle,
            share_article_id,
            "Share article",
            error_cls=ShareArticleNotFound,
        )

        deleted_count = DefaultShareContentService.delete_default_share_content_bulk(
            year, share_article, unit, size, share_option=parsed["share_option"]
        )

        return Response(
            {
                "message": f"Successfully deleted {deleted_count} default share content objects",
                "deleted_count": deleted_count,
            },
            status=status.HTTP_200_OK,
        )


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

_DAY_CHANGE_DEFAULTS = {
    "harvesting_day": "default_harvesting_day",
    "packing_day": "default_packing_day",
    "washing_day": "default_washing_day",
    "cleaning_day": "default_cleaning_day",
    "get_current_stock_day": "default_get_current_stock_day",
}


def _build_day_data(share: Share, day_number: int) -> dict[str, Any]:
    """Build day-level planning data dict from a Share instance."""
    delivery_day = share.delivery_day

    row: dict[str, Any] = {
        "id": day_number + 1,
        "delivery_day": day_number,
        "changed_day_number": share.changed_day_number,
    }

    for field, default_attr in _DAY_CHANGE_DEFAULTS.items():
        value = getattr(share, field)
        row[field] = value
        row[f"{field}_changed"] = (
            value != getattr(delivery_day, default_attr) if value is not None else False
        )

    return row
