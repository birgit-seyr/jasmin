from __future__ import annotations

import logging
from typing import Any

from django.db.models import QuerySet
from drf_spectacular.utils import (
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsOffice, RolePermissionsMixin
from core.parsers import SizeLimitedJSONParser
from core.serializers import ErrorResponseSerializer

from ..errors import ShareImportApplyFailed, ShareImportValidationFailed
from ..models import (
    ExternalCodeMapping,
    ExternalShareDemand,
    ShareImportBatch,
)
from ..schemas import catalogue_param
from ..serializers.imports_serializer import (
    ExternalCodeMappingSerializer,
    ExternalShareDemandSerializer,
    ShareImportBatchOverviewSerializer,
    ShareImportBatchSerializer,
    ShareImportUploadSerializer,
)
from ..services.share_import_service import ShareImportService
from ..utils.query_params import validate_query_params
from ..utils.read_only_week import refuse_read_only_week

logger = logging.getLogger(__name__)


def _validation_failed_error() -> ShareImportValidationFailed:
    """The refusal both import paths answer with when row validation fails.

    It only says the file as a whole is unusable — WHICH rows failed and why
    travels in the same body, in the batch's ``validation_report``.
    """

    return ShareImportValidationFailed(
        "Some rows in the file are invalid, so the import was not applied. "
        "The per-row report shows which rows are affected and what to fix."
    )


def _batch_with_error_envelope() -> dict[str, Any]:
    """Raw schema for "the batch, with the canonical error envelope beside it".

    The preview's validation-failed body keeps the batch at the top level and
    carries the error keys next to it, so the documented schema is the union of
    the two existing components.

    Composed by reference rather than by copying ``ShareImportBatchSerializer``
    field instances into a second component: a copy is rebound onto a bare
    serializer that has neither ``get_file_url`` nor a ``Meta.model``, which
    drops ``file_url``'s nullability and leaves ``created_by``/``applied_by``
    untyped — and its duplicate ``status`` choice set costs the published
    ``ShareImportBatchStatusEnum`` its name.
    """

    return {
        "allOf": [
            {"$ref": "#/components/schemas/ShareImportBatch"},
            {"$ref": "#/components/schemas/ErrorResponse"},
        ]
    }


class ExternalCodeMappingViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    """CRUD for the external-code → internal-id translation table.

    Office users maintain this manually before they can import a CSV that
    references upstream codes.
    """

    read_permission = IsOffice
    write_permission = IsOffice
    serializer_class = ExternalCodeMappingSerializer
    queryset = ExternalCodeMapping.objects.all().order_by("kind", "external_code")

    @extend_schema(
        parameters=[
            catalogue_param(
                "mapping_kind",
                required=False,
                description="Which reference table the external code maps into",
            ),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[ExternalCodeMapping]:
        qs = super().get_queryset()
        params = validate_query_params(self.request, optional=["mapping_kind"])
        if kind := params["mapping_kind"]:
            qs = qs.filter(kind=kind)
        return qs


class ShareImportBatchViewSet(RolePermissionsMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only listing/detail for past import batches.

    Mutations (upload, validate, preview, apply) live on dedicated
    ``@action`` endpoints below — not standard CRUD.
    """

    read_permission = IsOffice
    write_permission = IsOffice
    serializer_class = ShareImportBatchSerializer
    queryset = ShareImportBatch.objects.all()
    parser_classes = [MultiPartParser, FormParser, SizeLimitedJSONParser]

    @extend_schema(
        parameters=[
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
            catalogue_param("import_batch_status", required=False),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[ShareImportBatch]:
        qs = super().get_queryset()
        params = validate_query_params(
            self.request, optional=["year", "delivery_week", "import_batch_status"]
        )
        if (year := params["year"]) is not None:
            qs = qs.filter(year=year)
        if (week := params["delivery_week"]) is not None:
            qs = qs.filter(delivery_week=week)
        if status_value := params["import_batch_status"]:
            qs = qs.filter(status=status_value)
        return qs

    @extend_schema(
        parameters=[
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
            catalogue_param("import_batch_status", required=False),
        ],
        responses={200: ShareImportBatchOverviewSerializer(many=True)},
    )
    @action(detail=False, methods=["get"], url_path="overview")
    def overview(self, request: Request) -> Response:
        """The past import batches without their reports."""
        batches = self.get_queryset().defer("validation_report", "diff_report")
        return Response(ShareImportBatchOverviewSerializer(batches, many=True).data)

    # ---- 1. upload + parse + validate -----------------------------------

    @extend_schema(
        request=ShareImportUploadSerializer,
        responses={
            201: ShareImportBatchSerializer,
            # Ingest is idempotent on (year, week, bytes), so the file in force
            # for that week is refused here — with the batch id and status in
            # ``details`` — instead of coming back as a success whose preview
            # and apply both answer 400. A read-only week is refused too
            # (``PastWeekError``).
            409: ErrorResponseSerializer,
        },
    )
    @action(
        detail=False,
        methods=["post"],
        url_path="upload",
        parser_classes=[MultiPartParser, FormParser],
    )
    def upload(self, request: Request) -> Response:
        serializer = ShareImportUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        f = serializer.validated_data["file"]
        year = serializer.validated_data["year"]
        week = serializer.validated_data["delivery_week"]
        # The office imports no week the planning shows read-only. The host's
        # sync calls the service directly and is never refused.
        refuse_read_only_week(year, week)

        batch = ShareImportService.ingest_upload(
            file_bytes=f.read(),
            original_filename=f.name,
            year=year,
            delivery_week=week,
            uploaded_by=request.user,
        )
        # Run parse+validate synchronously so the user gets immediate
        # feedback. Heavy files could move to a Huey task. An applied batch
        # never reaches this point — ``ingest_upload`` refuses its bytes with
        # a 409.
        ShareImportService.parse_and_validate(batch)
        batch.refresh_from_db()
        return Response(
            ShareImportBatchSerializer(batch, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    # ---- 2. preview -----------------------------------------------------

    @extend_schema(
        request=None,
        responses={
            200: ShareImportBatchSerializer,
            # A superset of the canonical error envelope: the batch itself
            # (status + validation_report) stays at the top level so the UI can
            # render the per-row error table, and the ``code``/``message`` pair
            # sits beside it so the client can translate the refusal.
            400: OpenApiResponse(
                response=_batch_with_error_envelope(),
                description=(
                    "Validation failed — batch with validation_report, "
                    "plus the error code and message."
                ),
            ),
        },
    )
    @action(detail=True, methods=["post"], url_path="preview")
    def preview(self, request: Request, pk: str | None = None) -> Response:
        batch = self.get_object()
        outcome = ShareImportService.parse_and_validate(batch)
        if not outcome.is_ok:
            batch.refresh_from_db()
            return Response(
                {
                    **ShareImportBatchSerializer(
                        batch, context={"request": request}
                    ).data,
                    **_validation_failed_error().to_dict(),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        ShareImportService.build_preview(batch, outcome.rows)
        batch.refresh_from_db()
        return Response(
            ShareImportBatchSerializer(batch, context={"request": request}).data
        )

    # ---- 3. apply -------------------------------------------------------

    @extend_schema(
        request=None,
        responses={
            200: ShareImportBatchSerializer,
            # Validation-failed shape: the ``code``/``message`` pair the client
            # translates, the nested ``batch`` carrying the per-row report, and
            # ``detail`` for callers that already read it. The defensive
            # ``ShareImportApplyFailed`` path below maps to the canonical error
            # envelope instead (rare).
            400: inline_serializer(
                name="ShareImportApplyValidationFailedResponse",
                fields={
                    "code": drf_serializers.CharField(),
                    "message": drf_serializers.CharField(),
                    "detail": drf_serializers.CharField(),
                    "batch": ShareImportBatchSerializer(),
                },
            ),
            # ``PastWeekError``: the batch's week is read-only.
            409: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="apply")
    def apply(self, request: Request, pk: str | None = None) -> Response:
        batch = self.get_object()
        refuse_read_only_week(batch.year, batch.delivery_week)
        outcome = ShareImportService.parse_and_validate(batch)
        if not outcome.is_ok:
            batch.refresh_from_db()
            return Response(
                {
                    **_validation_failed_error().to_dict(),
                    "detail": "Validation failed; cannot apply.",
                    "batch": ShareImportBatchSerializer(
                        batch, context={"request": request}
                    ).data,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            ShareImportService.apply(batch, outcome.rows, applied_by=request.user)
        except ValueError as exc:
            # Defensive: any remaining low-level numeric/parsing failure from
            # the import pipeline. Domain failures (wrong status etc.) are
            # raised as ``CommissioningError`` by the service directly. The
            # exception's text can carry internal detail, so it is logged and
            # the client gets the generic message.
            logger.error(
                "Applying share import batch %s failed", batch.pk, exc_info=exc
            )
            raise ShareImportApplyFailed("The import could not be applied.") from exc
        batch.refresh_from_db()
        return Response(
            ShareImportBatchSerializer(batch, context={"request": request}).data
        )


class ExternalShareDemandViewSet(RolePermissionsMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only access to the applied weekly demand."""

    read_permission = IsOffice
    write_permission = IsOffice
    serializer_class = ExternalShareDemandSerializer
    queryset = ExternalShareDemand.objects.all()

    @extend_schema(
        parameters=[
            # Optional filters: the list is "all demands", narrowable by week.
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[ExternalShareDemand]:
        qs = super().get_queryset()
        # year/delivery_week are optional filters here (the list is "all demands",
        # narrowable by week) — validated as ints when present.
        params = validate_query_params(self.request, optional=["year", "delivery_week"])
        if (year := params["year"]) is not None:
            qs = qs.filter(year=year)
        if (week := params["delivery_week"]) is not None:
            qs = qs.filter(delivery_week=week)
        return qs
