from __future__ import annotations

from typing import Any

from django.db import transaction
from django.db.models import F, QuerySet, prefetch_related_objects
from django.http import HttpResponse
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    OpenApiTypes,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from isoweek import Week
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsOffice, IsStaff, RolePermissionsMixin
from apps.authz.scoping import enforce_privileged
from apps.shared.request_utils import auth_user, body
from core.serializers import ErrorResponseSerializer

from ..errors import (
    CommissioningError,
    CrateNotFound,
    ForecastAlreadyPlanned,
    ForecastNotFound,
    PastWeekError,
    PlotInUse,
    ShareArticleNotFound,
)
from ..models import (
    Crate,
    Forecast,
    Harvest,
    Plot,
    Purchase,
    ShareArticle,
    Waste,
)
from ..schemas import (
    EXPORT_DATE_RANGE_PARAMETERS,
    catalogue_param,
)
from ..serializers import (
    AdditionalTheoreticalAmountRequestSerializer,
    BulkIdsRequestSerializer,
    DocumentationSummaryRowSerializer,
    ForecastSerializer,
    HarvestBulkSetAsExpectedRequestSerializer,
    HarvestSerializer,
    PlotSerializer,
    PurchaseBulkSetAsExpectedRequestSerializer,
    PurchaseSerializer,
    WasteSerializer,
)
from ..serializers.documentation_serializer import ForecastRowSerializer
from ..services import (
    DocumentationExportService,
    DocumentationSummaryService,
    ForecastService,
    GenericDocumentationService,
)
from ..services.order_content_locks import lock_order_lines_of_forecast
from ..services.recompute import recompute_order_contents
from ..utils.lookup import get_or_404
from ..utils.query_params import DOCUMENTATION_MODELS, validate_query_params
from ..utils.read_only_week import refuse_read_only_week
from ..utils.validation_utils import parse_bulk_ids
from .base_viewsets import BaseArchivableViewSet, CanBeDeletedDestroyMixin

_EXPORT_DATE_PARAMETERS = [
    *EXPORT_DATE_RANGE_PARAMETERS,
    catalogue_param(
        "summed",
        required=False,
        description="If true, sum amounts by share article instead of listing individual rows.",
    ),
]

# Shared schema for create/update endpoints that echo the freshly written
# row in documentation-summary shape instead of the model serializer.
_SUMMARY_ROW_RESPONSE = OpenApiResponse(
    response=DocumentationSummaryRowSerializer,
    description=(
        "The freshly written row echoed in documentation-summary shape "
        "(see the summary action). May be ``{}`` when the row no longer "
        "matches the summary filters. Note: two seeded harvest storages add "
        "dynamic ``storage_<id>`` boolean keys not listed here."
    ),
)

_CSV_EXPORT_RESPONSES = {
    (200, "text/csv"): OpenApiTypes.BINARY,
    400: ErrorResponseSerializer,
}

# Request body of the two additional-theoretical-amount actions:
# ``model`` discriminates the documentation model; the remaining keys are
# that model's row fields, consumed verbatim by the service.
_ADDITIONAL_THEORETICAL_REQUEST = {
    "application/json": {
        "type": "object",
        "properties": {
            "model": {
                "type": "string",
                "enum": list(DOCUMENTATION_MODELS),
                "description": "Documentation model the row belongs to.",
            },
        },
        "required": ["model"],
        "additionalProperties": {},
    }
}


def _csv_export_response(request: Request, model: str) -> HttpResponse:
    """Thin wrapper that delegates to :class:`DocumentationExportService`.

    The date pair is required and goes through the catalogue's ``date`` kind,
    so the service receives ``date`` objects and a missing or malformed value
    is a 400 naming the parameter before any row is read.
    """
    params = validate_query_params(
        request, required=["date_from", "date_to"], optional=["summed"]
    )
    return DocumentationExportService.export_csv(
        model=model,
        date_from=params["date_from"],
        date_to=params["date_to"],
        summed=bool(params["summed"]),
    )


def _validated_model(request: Request) -> str:
    """Return the lowercased ``model`` discriminator from the request body.

    Raises :class:`CommissioningError` (rendered as 400) when it isn't one of
    :data:`DOCUMENTATION_MODELS`. Used by the two additional-theoretical-amount
    actions, whose body uses ``model`` to pick the documentation model.
    """
    model = str(body(request).get("model") or "").lower()
    if model not in DOCUMENTATION_MODELS:
        raise CommissioningError(
            f"Invalid model '{model}'. Must be one of: {list(DOCUMENTATION_MODELS)}",
            field="model",
            code="documentation.invalid_model",
            # The refused value in machine-readable form as well as in the
            # message, so the client can show it without parsing prose.
            details={"model": model},
        )
    return model


def _enforce_office_for_wash_clean_amount(request: Request, model: str) -> None:
    """Every staff role reads the washing and cleaning lists, but only office
    and admin add or change their amounts; harvest and purchase amounts stay
    open to the crew."""
    if model in ("washamount", "cleanamount"):
        enforce_privileged(
            request,
            "Only the office may add or change washing and cleaning amounts.",
            privileged_roles=IsOffice.required_roles,
        )


def _validated_additional_theoretical_body(
    request: Request, *, partial: bool
) -> dict[str, Any]:
    """Validate an additional-theoretical body and check the FK ids it names.

    ``DocumentationSummaryService`` reads these keys straight into ORM lookups
    and model writes, so they are typed here first and the FK ids resolved: a
    non-numeric ``year`` is then a 400 and an unknown ``share_article`` id a
    404, rather than a string reaching the query or a ``DoesNotExist``
    escaping the service as a 500.

    ``partial=True`` (the update action, which takes the row's identity from
    the stored instance) leaves absent keys absent, so the service can still
    tell "amount not sent" from "amount set to 0".
    """
    serializer = AdditionalTheoreticalAmountRequestSerializer(
        data=body(request), partial=partial
    )
    serializer.is_valid(raise_exception=True)
    data: dict[str, Any] = dict(serializer.validated_data)

    if "share_article" in data:
        get_or_404(
            ShareArticle,
            data["share_article"],
            "Share article",
            error_cls=ShareArticleNotFound,
        )
    if data.get("harvesting_crate"):
        get_or_404(Crate, data["harvesting_crate"], "Crate", error_cls=CrateNotFound)
    return data


def _refuse_another_week(model: str, pk: str, data: dict[str, Any]) -> None:
    """Refuse an update whose body names another week than the stored row's.

    The update always writes into the stored row's week, so a client listing an
    entry of next week among this week's rows would change next week's entry
    with what was meant for this week. The callers send the week they list,
    which for a row of that week is its own. A missing row is left to the
    update's own lookup.
    """
    week_fields = ("year", "delivery_week")
    sent = {field: data[field] for field in week_fields if field in data}
    if not sent:
        return
    actual_model = DocumentationSummaryService.MODEL_MAPPING[model]["actual"]
    stored = actual_model._default_manager.filter(id=pk).values(*week_fields).first()
    if stored is None:
        return
    named = {**stored, **sent}
    if named == stored:
        return
    # A client without a translation for the code shows this message, so it
    # says what to do.
    raise CommissioningError(
        f"This entry belongs to week {stored['delivery_week']} of {stored['year']}, "
        f"not to week {named['delivery_week']} of {named['year']}. "
        "Please reload the page and try again.",
        field=next(field for field in week_fields if named[field] != stored[field]),
        code="documentation.week_mismatch",
        # The entry's own week, so a client can name it without parsing prose.
        details={"year": stored["year"], "delivery_week": stored["delivery_week"]},
    )


def _refuse_read_only_weeks(
    validated_data: dict[str, Any], instance: Any | None = None
) -> None:
    """Refuse a write that touches a week the documentation pages show read-only.

    An update is checked against the stored row's week and against the week the
    body moves it to, so a row can neither be changed in a closed week nor moved
    into one.
    """
    if instance is not None:
        refuse_read_only_week(instance.year, instance.delivery_week)
    year = validated_data.get("year", getattr(instance, "year", None))
    week = validated_data.get("delivery_week", getattr(instance, "delivery_week", None))
    if year is not None and week is not None:
        refuse_read_only_week(year, week)


def _refuse_read_only_stored_week(model: str, pk: str) -> None:
    """Refuse an additional-theoretical update of an entry in a read-only week.

    A missing row is left to the update's own lookup.
    """
    week_fields = ("year", "delivery_week")
    actual_model = DocumentationSummaryService.MODEL_MAPPING[model]["actual"]
    stored = actual_model._default_manager.filter(id=pk).values(*week_fields).first()
    if stored is not None:
        refuse_read_only_week(stored["year"], stored["delivery_week"])


def _refuse_read_only_bulk_items(items: list[dict[str, Any]]) -> None:
    for item in items:
        refuse_read_only_week(item["year"], item["delivery_week"])


def _optional_summary_scope(instance: Any) -> dict[str, Any]:
    """``day_number``/``seller`` summary filters for an additional-theoretical row.

    All four discriminated models carry a nullable ``day_number``; only the
    purchase one carries a ``seller``. Each is included only when the instance
    has a non-null value — mirroring the summary action's "filter only when
    provided" semantics.
    """
    scope: dict[str, Any] = {}
    if instance.day_number is not None:
        scope["day_number"] = instance.day_number
    if getattr(instance, "seller_id", None) is not None:
        scope["seller"] = instance.seller_id
    return scope


def _summary_echo_response(
    instance: Any,
    model: str,
    status_code: int,
    *,
    extra: dict[str, Any] | None = None,
) -> Response:
    """Echo a freshly written documentation row in documentation-summary shape.

    Re-reads just the mutated row through ``get_summary`` so the client gets
    the same computed/stock fields the summary grid shows for it, then returns
    it with ``status_code`` — ``201`` on create, ``200`` on update (the latter
    is the contract the PATCH/PUT callers must honour). ``extra`` carries the
    per-model scope filters: ``seller`` for purchases, ``day_number`` for
    harvests, or the conditional pair from :func:`_optional_summary_scope` for
    the additional-theoretical models. Returns ``{}`` when the row no longer
    matches the summary filters.
    """
    summary_data = DocumentationSummaryService.get_summary(
        year=instance.year,
        delivery_week=instance.delivery_week,
        model=model,
        is_past=False,
        single_id=instance.id,
        **(extra or {}),
    )
    row = summary_data[0] if summary_data else {}
    return Response(row, status=status_code)


# The 409s are ``PlotAlreadyExists``.
@extend_schema_view(
    create=extend_schema(responses={201: PlotSerializer, 409: ErrorResponseSerializer}),
    update=extend_schema(responses={200: PlotSerializer, 409: ErrorResponseSerializer}),
    partial_update=extend_schema(
        responses={200: PlotSerializer, 409: ErrorResponseSerializer}
    ),
)
class PlotViewSet(
    CanBeDeletedDestroyMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    read_permission = IsStaff
    write_permission = IsOffice
    serializer_class = PlotSerializer
    not_deletable_error = PlotInUse

    @extend_schema(parameters=[catalogue_param("is_active")])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[Plot]:
        queryset = Plot.objects.all()
        is_active = validate_query_params(self.request, optional=["is_active"])[
            "is_active"
        ]
        if is_active is not None:
            queryset = queryset.filter(is_active=is_active)
        return queryset


def _with_links(forecast: Forecast) -> Forecast:
    """*forecast* with its variation and offer-group links loaded, for the
    response: the serializer renders them as flags, which would otherwise
    query each relation. A prefetch the update kept (its links unchanged) is
    reused."""
    prefetch_related_objects(
        [forecast], "forecastsharetypevariation_set", "forecastoffergroup_set"
    )
    return forecast


class ForecastViewSet(BaseArchivableViewSet):
    serializer_class = ForecastSerializer

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.forecast_service = ForecastService()

    @transaction.atomic
    def perform_destroy(self, instance: Forecast) -> None:
        # Deleting a Forecast cascade-deletes its ShareContent rows + the
        # forecast-linked TheoreticalHarvest rows from today on, and with them
        # their stock movements — but the plain DRF destroy never recomputes. Capture those
        # movements first, then re-cascade snapshots + re-derive actual
        # corrections so the stock projection isn't left permanently too high
        # (mirrors delete_share_planning; the create/update paths warn about
        # exactly this strand).
        from django.db.models import Q

        from ..models import MovementShareArticle, ShareContent
        from ..models.movements import share_content_movement_q
        from ..services.snapshot_service import SnapshotService
        from ..services.theoretical_objects import recalculate_actual_corrections

        refuse_read_only_week(instance.year, instance.delivery_week)
        order_content_ids = lock_order_lines_of_forecast(instance)
        share_contents = ShareContent.objects.filter(forecast=instance)
        # Wide capture (both movement halves) plus this Forecast's own
        # theoretical-harvest movements: TheoreticalHarvest rows linked directly
        # via the ``forecast`` FK carry ``share_content=NULL``, so the
        # share-content-based helper alone wouldn't reach them.
        affected_movements = list(
            MovementShareArticle.objects.filter(
                share_content_movement_q(share_contents)
                | Q(theoretical_harvest__forecast=instance)
            )
        )

        super().perform_destroy(instance)

        # The theoretical_sum locks before the current_balance ones, as in every
        # other path, and one cascade over everything.
        deferred_movements = list(affected_movements)
        if affected_movements:
            recalculate_actual_corrections(
                affected_movements, collect_movements=deferred_movements
            )
        # An order line's harvest went with the forecast, unless another one of
        # the article, in another unit, still plans it.
        recompute_order_contents(
            order_content_ids, collect_movements=deferred_movements
        )
        if deferred_movements:
            SnapshotService.cascade_for_movements(deferred_movements)

    def scope_queryset(self, queryset: QuerySet[Forecast]) -> QuerySet[Forecast]:
        # Joins only, no filters: ``list`` below answers from the service and
        # never reaches this queryset, so a year/week filter here could only
        # narrow a DETAIL route — turning a row that exists into a 404 and a
        # valid PATCH into a 400 over the page's own week parameters.
        return queryset.select_related("share_article", "plot").prefetch_related(
            "forecastsharetypevariation_set", "forecastoffergroup_set"
        )

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("is_past"),
        ],
        description="List forecasts. When year and delivery_week are provided, "
        "returns flattened data with variation and offer group flags.",
        responses={200: ForecastRowSerializer(many=True)},
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # year + delivery_week are REQUIRED (the @extend_schema documents them
        # as such, and the only caller always sends both). Enforcing it keeps
        # every list call on the prefetched ``get_forecasts_with_relations``
        # path — ``optional`` validation would let a no-param request
        # fall through to an unfiltered, unprefetched ``super().list()`` over
        # every forecast row (N+1 on share_article / plot + variation/offer
        # reverse relations).
        params = validate_query_params(
            request, required=["year", "delivery_week"], optional=["is_past"]
        )
        forecasts_data = self.forecast_service.get_forecasts_with_relations(
            year=params["year"],
            delivery_week=params["delivery_week"],
            is_past=params["is_past"],
        )
        return Response(forecasts_data, status=status.HTTP_200_OK)

    @extend_schema(
        description="Create a forecast with related variation and offer group objects."
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_weeks(serializer.validated_data)

        forecast = self.forecast_service.create_forecast_with_related_objects(
            validated_data=serializer.validated_data
        )

        response_serializer = self.get_serializer(_with_links(forecast))
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(
        description="Update a forecast and its related variation and offer group objects."
    )
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        instance = self.get_object()

        serializer = self.get_serializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_weeks(serializer.validated_data, instance)

        forecast = self.forecast_service.update_forecast_with_related_objects(
            instance=instance, validated_data=serializer.validated_data
        )

        response_serializer = self.get_serializer(_with_links(forecast))
        return Response(response_serializer.data)

    @extend_schema(
        description=(
            "Copy selected forecasts to the next delivery week. Ids that match "
            "no forecast, forecasts the next week already plans, and forecasts "
            "whose next week is read-only (`code` `commissioning.past_week`) "
            "are reported in `errors` while the rest are still copied; only a "
            "request where none of the ids match is a 404."
        ),
        request=BulkIdsRequestSerializer,
        responses={
            201: inline_serializer(
                name="ForecastBulkCopyResponse",
                fields={
                    "success": drf_serializers.BooleanField(),
                    "errors": drf_serializers.ListField(
                        child=inline_serializer(
                            name="ForecastBulkCopyError",
                            fields={
                                "id": drf_serializers.CharField(),
                                "error": drf_serializers.CharField(),
                                # The refusal's stable code.
                                "code": drf_serializers.CharField(required=False),
                            },
                        )
                    ),
                },
            ),
            # ``RequiredFieldMissing`` — empty/missing ``ids``.
            400: ErrorResponseSerializer,
            # ``ForecastNotFound`` — collection POST, no auto-404.
            404: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["post"])
    @transaction.atomic
    def bulk_copy_to_next_week(
        self, request: Request, *args: Any, **kwargs: Any
    ) -> Response:
        selected_ids = parse_bulk_ids(request)

        # Prefetch the variation / offer-group relations the per-forecast copy
        # walks (bulk_copy_forecast_to_next_week reads
        # forecastsharetypevariation_set / forecastoffergroup_set .all()), so a
        # multi-forecast copy doesn't fan out into per-instance relation queries.
        forecast_instances = Forecast.objects.filter(
            id__in=selected_ids
        ).prefetch_related("forecastsharetypevariation_set", "forecastoffergroup_set")

        found_ids = set()
        already_planned_ids = set()
        read_only_refusals: dict[str, PastWeekError] = {}
        for instance in forecast_instances:
            found_ids.add(str(instance.id))
            next_week = Week(instance.year, instance.delivery_week) + 1
            try:
                refuse_read_only_week(next_week.year, next_week.week)
            except PastWeekError as exc:
                read_only_refusals[str(instance.id)] = exc
                continue
            # The service returns ``None`` instead of a copy when the next week
            # already holds a twin (same article / unit / size), so the return
            # value is what says whether a row was actually written.
            copied = self.forecast_service.bulk_copy_forecast_to_next_week(
                instance=instance,
                validated_data={},
            )
            if copied is None:
                already_planned_ids.add(str(instance.id))

        if not found_ids:
            raise ForecastNotFound("No valid forecasts found")

        # A selection where only some ids are copied still copies the rest, so
        # name the skipped ones rather than answering a bare success the caller
        # would read as "all ten were copied". Order follows the request.
        errors = []
        for selected_id in dict.fromkeys(selected_ids):
            if selected_id not in found_ids:
                errors.append(
                    {
                        "id": selected_id,
                        "error": "Forecast not found",
                        "code": ForecastNotFound.code,
                    }
                )
            elif selected_id in read_only_refusals:
                refusal = read_only_refusals[selected_id]
                errors.append(
                    {"id": selected_id, "error": refusal.message, "code": refusal.code}
                )
            elif selected_id in already_planned_ids:
                errors.append(
                    {
                        "id": selected_id,
                        "error": "Already planned for the next week",
                        "code": ForecastAlreadyPlanned.code,
                    }
                )

        return Response(
            {"success": True, "errors": errors}, status=status.HTTP_201_CREATED
        )


class _MovementSourceDestroyMixin:
    movement_source_fk: str  # "harvest" / "purchase" / "waste"

    @transaction.atomic
    def perform_destroy(self, instance) -> None:
        """Re-cascade stock snapshots after deleting a movement-source row
        (Harvest/Purchase/Waste).

        Deleting the row cascade-deletes its ``MovementShareArticle`` (the
        source FK is ``on_delete=CASCADE``); the plain DRF destroy never
        recomputes, so capture the movement BEFORE the delete and re-cascade
        the affected entity. A deleted correction may have carried its day's
        theoretical, which another correction of that day then takes over
        (``recalculate_actual_corrections``).

        On the method rather than the mixin class: drf-spectacular publishes
        a class docstring as the description of the viewset's operations.
        """
        from ..models import MovementShareArticle
        from ..services.snapshot_service import SnapshotService
        from ..services.theoretical_objects import (
            correction_dimension,
            lock_theoretical_sums,
            recalculate_actual_corrections,
        )

        refuse_read_only_week(instance.year, instance.delivery_week)
        affected_movements = list(
            MovementShareArticle.objects.filter(**{self.movement_source_fk: instance})
        )
        corrections = [m for m in affected_movements if m.counted_amount is not None]
        lock_theoretical_sums(correction_dimension(m) for m in corrections)
        super().perform_destroy(instance)
        if not affected_movements:
            return
        corrected: list[MovementShareArticle] = []
        if corrections:
            recalculate_actual_corrections(corrections, collect_movements=corrected)
        SnapshotService.cascade_for_movements([*affected_movements, *corrected])


class WasteViewSet(_MovementSourceDestroyMixin, BaseArchivableViewSet):
    movement_source_fk = "waste"
    serializer_class = WasteSerializer

    def scope_queryset(self, queryset: QuerySet) -> QuerySet:
        return queryset.select_related("share_article").annotate(
            share_article_name=F("share_article__name")
        )

    def apply_list_filters(self, queryset: QuerySet) -> QuerySet:
        params = validate_query_params(
            self.request, optional=["year", "delivery_week", "day_number"]
        )
        year = params["year"]
        delivery_week = params["delivery_week"]
        day_number = params["day_number"]

        if year is not None:
            queryset = queryset.filter(year=year)
        if delivery_week is not None:
            queryset = queryset.filter(delivery_week=delivery_week)
        if day_number is not None:
            queryset = queryset.filter(day_number=day_number)

        return queryset

    @extend_schema(
        parameters=[
            # Optional filters, exactly as ``apply_list_filters`` treats them: each
            # narrows the list when present, and a bare call returns the
            # unfiltered set.
            catalogue_param("year", required=False),
            catalogue_param("delivery_week", required=False),
            catalogue_param("day_number", required=False),
            catalogue_param("is_past"),
        ],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(description="Create a waste record with related objects.")
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_weeks(serializer.validated_data)

        waste = GenericDocumentationService.create_with_related_objects(
            Waste,
            # ``created_by`` is read-only on the serializer — stamp it here.
            validated_data={
                **serializer.validated_data,
                "created_by": auth_user(request),
            },
        )

        response_serializer = self.get_serializer(waste)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(description="Update a waste record with related objects.")
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        instance = self.get_object()

        serializer = self.get_serializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_weeks(serializer.validated_data, instance)

        waste = GenericDocumentationService.update_with_related_objects(
            instance=instance, validated_data=serializer.validated_data
        )

        response_serializer = self.get_serializer(waste)
        return Response(response_serializer.data)


# ``partial_update`` is inherited from ``UpdateModelMixin`` (it routes into
# ``update`` below), so its schema has to be declared at class level.
@extend_schema_view(
    partial_update=extend_schema(
        description="Update a purchase and return its updated summary.",
        responses={200: _SUMMARY_ROW_RESPONSE},
    )
)
class PurchaseViewSet(_MovementSourceDestroyMixin, BaseArchivableViewSet):
    movement_source_fk = "purchase"
    serializer_class = PurchaseSerializer

    def scope_queryset(self, queryset: QuerySet) -> QuerySet:
        # The serializer reads the organic status from the share article.
        return queryset.select_related("share_article")

    @extend_schema(
        description="Create a purchase with related objects and return its summary.",
        responses={201: _SUMMARY_ROW_RESPONSE},
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_weeks(serializer.validated_data)

        purchase = GenericDocumentationService.create_or_fill_placeholder(
            Purchase,
            # ``created_by`` is read-only on the serializer — stamp it here.
            validated_data={
                **serializer.validated_data,
                "created_by": auth_user(request),
            },
        )

        return _summary_echo_response(
            purchase,
            "purchase",
            status.HTTP_201_CREATED,
            extra={"seller": purchase.seller_id},
        )

    @extend_schema(
        description="Update a purchase and return its updated summary.",
        responses={200: _SUMMARY_ROW_RESPONSE},
    )
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        instance = self.get_object()

        serializer = self.get_serializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_weeks(serializer.validated_data, instance)

        purchase = GenericDocumentationService.update_with_related_objects(
            instance=instance, validated_data=serializer.validated_data
        )

        return _summary_echo_response(
            purchase,
            "purchase",
            status.HTTP_200_OK,
            extra={"seller": purchase.seller_id},
        )

    @extend_schema(
        description="Set theoretical/expected purchase amounts as actual purchases.",
        request=PurchaseBulkSetAsExpectedRequestSerializer,
        responses={204: None},
    )
    @action(detail=False, methods=["post"])
    def bulk_set_as_expected(self, request: Request) -> Response:
        serializer = PurchaseBulkSetAsExpectedRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_bulk_items(serializer.validated_data["selectedData"])
        DocumentationSummaryService.bulk_set_purchase_as_expected(
            serializer.validated_data
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        description="Export purchase data as CSV for a date range.",
        parameters=_EXPORT_DATE_PARAMETERS,
        responses=_CSV_EXPORT_RESPONSES,
    )
    @action(detail=False, methods=["get"])
    def export_csv(self, request: Request) -> HttpResponse:
        return _csv_export_response(request, model="purchase")


class DocumentationSummaryViewSet(RolePermissionsMixin, viewsets.ViewSet):
    """
    Shared endpoints for documentation summaries across all models
    (harvest, purchase, washamount, cleanamount).
    """

    read_permission = IsStaff
    write_permission = IsStaff
    # Pure ViewSet — every @action below has its own @extend_schema.
    # Class-level placeholder silences spectacular's "unable to guess
    # serializer" warning without affecting the actual schema.
    # ``inline_serializer`` gives the placeholder a unique component
    # name (plain ``serializers.Serializer`` would produce "" + warning).
    serializer_class = inline_serializer(
        name="DocumentationSummaryPlaceholder", fields={}
    )

    @extend_schema(
        parameters=[
            catalogue_param("year", required=True),
            catalogue_param("delivery_week", required=True),
            catalogue_param("day_number", required=False),
            catalogue_param("is_past"),
            catalogue_param("model", required=True),
            catalogue_param("seller"),
            catalogue_param("is_preparation_lists"),
        ],
        description="Get documentation summary grouped by share article, unit, and size.",
        responses={
            200: OpenApiResponse(
                response=DocumentationSummaryRowSerializer(many=True),
                description=(
                    "Summary rows in documentation-summary shape. Per-model "
                    "amount keys are prefixed with the requested model; two "
                    "seeded harvest storages add dynamic ``storage_<id>`` "
                    "boolean keys not listed in the schema."
                ),
            )
        },
    )
    @action(detail=False, methods=["get"])
    def summary(self, request: Request) -> Response:
        params = validate_query_params(
            request,
            required=["year", "delivery_week", "model"],
            optional=[
                "day_number",
                "is_past",
                "seller",
                "is_preparation_lists",
            ],
        )

        results = DocumentationSummaryService.get_summary(
            params["year"],
            params["delivery_week"],
            params["model"],
            params["day_number"],
            params["is_past"],
            seller=params["seller"],
            is_preparation_lists=params["is_preparation_lists"],
        )
        return Response(results, status=status.HTTP_200_OK)

    @extend_schema(
        description="Add an additional theoretical amount for any documentation model.",
        # Not HarvestSerializer: ``model`` is the load-bearing discriminator
        # and the remaining keys are the per-model row fields the service
        # consumes — a model serializer can't express that.
        request=_ADDITIONAL_THEORETICAL_REQUEST,
        responses={
            201: _SUMMARY_ROW_RESPONSE,
            404: ErrorResponseSerializer,
        },
    )
    @action(detail=False, methods=["post"])
    def add_additional_theoretical_amount(self, request: Request) -> Response:
        model = _validated_model(request)
        _enforce_office_for_wash_clean_amount(request, model)
        data = _validated_additional_theoretical_body(request, partial=False)
        refuse_read_only_week(data["year"], data["delivery_week"])

        instance = DocumentationSummaryService.add_additional_theoretical_amount(
            data, model
        )

        return _summary_echo_response(
            instance,
            model,
            status.HTTP_201_CREATED,
            extra=_optional_summary_scope(instance),
        )

    @extend_schema(
        description="Update an existing additional theoretical amount for any documentation model.",
        parameters=[
            OpenApiParameter(name="id", location=OpenApiParameter.PATH, type=str)
        ],
        request=_ADDITIONAL_THEORETICAL_REQUEST,
        responses={200: _SUMMARY_ROW_RESPONSE},
    )
    @action(
        detail=False,
        methods=["patch", "put"],
        url_path="update_additional_theoretical_amount/(?P<pk>[^/.]+)",
    )
    def update_additional_theoretical_amount(
        self, request: Request, pk: str
    ) -> Response:
        model = _validated_model(request)
        _enforce_office_for_wash_clean_amount(request, model)
        data = _validated_additional_theoretical_body(request, partial=True)
        _refuse_another_week(model, pk, data)
        _refuse_read_only_stored_week(model, pk)

        instance = DocumentationSummaryService.update_additional_theoretical_amount(
            data, pk, model
        )

        # 200, not 201 — this PATCH/PUT action updates an existing row.
        return _summary_echo_response(
            instance,
            model,
            status.HTTP_200_OK,
            extra=_optional_summary_scope(instance),
        )


# ``partial_update`` is inherited from ``UpdateModelMixin`` (it routes into
# ``update`` below), so its schema has to be declared at class level.
@extend_schema_view(
    partial_update=extend_schema(
        description="Update a harvest and return its updated summary.",
        responses={200: _SUMMARY_ROW_RESPONSE},
    )
)
class HarvestViewSet(_MovementSourceDestroyMixin, BaseArchivableViewSet):
    movement_source_fk = "harvest"
    read_permission = IsStaff
    write_permission = IsStaff
    serializer_class = HarvestSerializer

    @extend_schema(
        description="Create a harvest with related objects and return its summary.",
        responses={201: _SUMMARY_ROW_RESPONSE},
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_weeks(serializer.validated_data)

        harvest = GenericDocumentationService.create_or_fill_placeholder(
            Harvest,
            # ``created_by`` is read-only on the serializer — stamp it here.
            validated_data={
                **serializer.validated_data,
                "created_by": auth_user(request),
            },
        )

        return _summary_echo_response(
            harvest,
            "harvest",
            status.HTTP_201_CREATED,
            extra={"day_number": harvest.day_number},
        )

    @extend_schema(
        description="Update a harvest and return its updated summary.",
        responses={200: _SUMMARY_ROW_RESPONSE},
    )
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        instance = self.get_object()

        serializer = self.get_serializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_weeks(serializer.validated_data, instance)

        harvest = GenericDocumentationService.update_with_related_objects(
            instance=instance, validated_data=serializer.validated_data
        )

        return _summary_echo_response(
            harvest,
            "harvest",
            status.HTTP_200_OK,
            extra={"day_number": harvest.day_number},
        )

    @extend_schema(
        description="Set theoretical/expected harvest amounts as actual harvests.",
        request=HarvestBulkSetAsExpectedRequestSerializer,
        responses={204: None},
    )
    @action(detail=False, methods=["post"])
    def bulk_set_as_expected(self, request: Request) -> Response:
        serializer = HarvestBulkSetAsExpectedRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _refuse_read_only_bulk_items(serializer.validated_data["selectedData"])
        DocumentationSummaryService.bulk_set_as_expected(serializer.validated_data)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        description="Export harvest data as CSV for a date range.",
        parameters=_EXPORT_DATE_PARAMETERS,
        responses=_CSV_EXPORT_RESPONSES,
    )
    @action(detail=False, methods=["get"])
    def export_csv(self, request: Request) -> HttpResponse:
        return _csv_export_response(request, model="harvest")
