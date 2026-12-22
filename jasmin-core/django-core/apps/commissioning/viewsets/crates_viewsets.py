from __future__ import annotations

import datetime
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from drf_spectacular.utils import (
    extend_schema,
    extend_schema_view,
)
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import IsOffice, IsStaff, RolePermissionsMixin
from apps.shared.request_utils import body
from core.db_locks import acquire_advisory_xact_lock
from core.errors import JasminError
from core.serializers import ErrorResponseSerializer

from ..constants import crates_should_be_on_documents, get_default_tax_rate_crates
from ..errors import (
    CompositeIdInvalid,
    CrateContentInvoiceMissingRequired,
    CrateDeliveryNoteContentMissingRequired,
    CrateNetPriceInUse,
    CrateNotFound,
    CratesDisabledOnDocuments,
    DeliveryNoteNotFound,
    InvalidAmount,
    InvoiceNotFound,
)
from ..models import (
    Crate,
    CrateContentInvoiceReseller,
    CrateDeliveryNoteContent,
    CrateNetPrice,
    DeliveryNoteReseller,
    InvoiceReseller,
)
from ..schemas import catalogue_param
from ..serializers import (
    CrateContentInvoiceResellerSerializer,
    CrateDeliveryNoteContentSerializer,
    CrateDeliveryNoteContentWriteRequestSerializer,
    CrateInvoiceContentWriteRequestSerializer,
    CrateItemSummarySerializer,
    CrateNetPriceSerializer,
)
from ..services import CrateContentService
from ..services.crate_lines import (
    CrateLineId,
    crate_line_id,
    crate_line_rows,
    parse_crate_line_id,
)
from ..services.crate_summary import (
    build_crate_summary_row,
    summarize_crate_items,
    summarize_crate_line,
)
from ..utils.iso_week_utils import date_from_order
from ..utils.lookup import get_or_404
from ..utils.query_params import validate_query_params
from ..utils.tax_rate_utils import resolve_crate_tax_rate
from .base_viewsets import CanBeDeletedDestroyMixin


def _get_tax_rate(crate: Crate, date: datetime.date) -> float:
    """Resolve a crate tax rate, falling back to the configured default."""
    return float(
        resolve_crate_tax_rate(crate, date, default=get_default_tax_rate_crates())
    )


def _validated_crate_write(
    serializer_class: type[drf_serializers.Serializer], request: Request
) -> dict[str, Any]:
    """Validate a crate-line create/update body and return its validated data.

    A missing, blank or non-integer ``amount`` reports the catalogued
    ``amount.invalid`` (400) the create endpoints already returned for it,
    rather than the serializer's generic ``validation_error``: unlike an order
    line, where a missing amount means zero, a crate line with no crate count
    is a malformed request. Every other field error is the serializer's own 400
    with a per-field ``details`` map.
    """
    serializer = serializer_class(data=request.data)
    if not serializer.is_valid() and "amount" in serializer.errors:
        raw = body(request).get("amount")
        if raw is None or raw == "":
            raise InvalidAmount("An amount is required.", field="amount")
        raise InvalidAmount(
            f"Invalid amount {raw!r} — expected a whole number of crates.",
            field="amount",
        )
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _crate_update_fields(
    data: dict[str, Any], resolve_tax_rate: Callable[[], float]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Split a validated crate update into ``(update_fields, new_row_defaults)``.

    ``update_fields`` is written to every row of the crate line, so it carries
    only the keys the client sent: a body without ``price_per_unit``,
    ``rabatt``, ``tax_rate`` or ``note`` keeps the stored values instead of
    clearing the price, discount or note of a document line. ``tax_rate`` is
    NOT NULL, so an explicit null resolves the crate's rate and writes that.

    ``new_row_defaults`` covers a row the service creates for the amount
    difference when the line has no rows: an omitted ``rabatt`` stores 0 (as
    ``create`` does) and an omitted ``tax_rate`` the resolved rate.
    """
    update_fields: dict[str, Any] = {
        field: data[field]
        for field in ("price_per_unit", "rabatt", "note")
        if field in data
    }
    new_row_defaults: dict[str, Any] = {}
    if "rabatt" not in data:
        new_row_defaults["rabatt"] = 0
    if data.get("tax_rate") is not None:
        update_fields["tax_rate"] = data["tax_rate"]
    elif "tax_rate" in data:
        update_fields["tax_rate"] = resolve_tax_rate()
    else:
        new_row_defaults["tax_rate"] = resolve_tax_rate()
    return update_fields, new_row_defaults


def _reject_if_crates_disabled() -> None:
    """Reject a manual crate write when the tenant keeps crates OFF documents.
    The office UI hides these controls, but the endpoints are still reachable
    (direct API / a stale tab) — this closes that bypass so the setting is
    honoured end-to-end."""
    if not crates_should_be_on_documents():
        raise CratesDisabledOnDocuments(
            "Crates are disabled on documents for this tenant."
        )


def _delivery_note_extras(delivery_note: DeliveryNoteReseller) -> dict[str, Any]:
    return {
        "delivery_note_id": str(delivery_note.id),
        "delivery_note_number": delivery_note.display_number,
        "delivery_note_prefix": delivery_note.prefix,
        "delivery_note_is_finalized": delivery_note.is_finalized,
    }


def _invoice_extras(invoice: InvoiceReseller) -> dict[str, Any]:
    return {
        "invoice_id": str(invoice.id),
        "invoice_number": invoice.display_number,
        "invoice_prefix": invoice.prefix,
        "invoice_is_finalized": invoice.is_finalized,
    }


def _crate_line_of_type(pk: str | None, crate_type: Crate) -> CrateLineId:
    """Parse the crate line id ``pk`` of a write whose body or query names
    ``crate_type``. A line of another crate type is a malformed request."""
    line_id = parse_crate_line_id(pk or "")
    if line_id.crate_type_id != str(crate_type.id):
        raise CompositeIdInvalid(
            f"Crate line {pk!r} is not a line of crate type {crate_type.id!r}.",
            code="crate_line.invalid_id",
        )
    return line_id


@dataclass(frozen=True)
class _DocumentCrateRows:
    """The crate rows of one crate type on one delivery note or invoice.

    A write to one of their lines reads them, picks the line it names and
    writes it, all under the per-(document, crate type) advisory lock, so no
    other write changes the line in between.
    """

    model: type[CrateDeliveryNoteContent] | type[CrateContentInvoiceReseller]
    document_field: str
    document: DeliveryNoteReseller | InvoiceReseller
    crate_type: Crate

    @property
    def lock_key(self) -> str:
        return (
            f"crate_totals:{type(self.document).__name__}:"
            f"{self.document.id}:{self.crate_type.id}"
        )

    def queryset(self) -> QuerySet:
        return self.model.objects.filter(
            **{self.document_field: self.document}, crate_type=self.crate_type
        )


def _write_crate_line(
    rows: _DocumentCrateRows,
    line_id: CrateLineId,
    amount: int,
    fields: tuple[dict[str, Any], dict[str, Any]],
) -> str:
    """Set the line ``line_id`` names to ``amount`` crates and stamp the
    update ``fields`` (see ``_crate_update_fields``) on its rows.

    The scope is the line's row pks, never its values: the service re-sums the
    scope after stamping a new price or rabatt, which a value filter would no
    longer match. The line's other rows take the amount change, so the row
    naming the line stays, and with it the line's id; a line of one row takes
    the change itself and goes when it reaches 0. A line whose named row is
    gone is written anew while the document has no crates of the type.

    Returns the pk of the row whose line answers the request: the named row,
    or the row written in its place.
    """
    update_fields, new_row_defaults = fields
    acquire_advisory_xact_lock(rows.lock_key)
    before = list(rows.queryset())
    line_pks = [row.pk for row in crate_line_rows(before, line_id)]
    others = [pk for pk in line_pks if pk != line_id.row_pk]
    CrateContentService.apply_total_amount_change(
        scope_qs=rows.model.objects.filter(pk__in=line_pks),
        adjustment_qs=rows.model.objects.filter(pk__in=others) if others else None,
        new_total_amount=amount,
        update_fields=update_fields,
        create_kwargs={
            rows.document_field: rows.document,
            "crate_type": rows.crate_type,
            **new_row_defaults,
        },
        model_class=rows.model,
        lock_key=rows.lock_key,
    )
    after = set(rows.queryset().values_list("pk", flat=True))
    created = sorted(after - {row.pk for row in before})
    if line_id.row_pk not in after and created:
        return created[0]
    return line_id.row_pk


def _delete_crate_line(rows: _DocumentCrateRows, line_id: CrateLineId) -> None:
    """Delete the rows of the line ``line_id`` names, under the lock the line's
    writes take."""
    acquire_advisory_xact_lock(rows.lock_key)
    line_pks = [row.pk for row in crate_line_rows(rows.queryset(), line_id)]
    rows.model.objects.filter(pk__in=line_pks).delete()


# The crate lines of one kind of reseller document, read and written as lines
# named ``{crate type id}_{row id}``. A subclass names the document: its row and
# document models, the field the rows point at it with (whose ``_id`` is also
# the request's parameter), its errors, and the date its crate prices and tax
# rates are read for. A comment, not a docstring: drf-spectacular would publish
# a class docstring as the description of the subclasses' operations.
class _DocumentCrateLineViewSet(RolePermissionsMixin, viewsets.ModelViewSet):
    read_permission = IsStaff
    write_permission = IsOffice

    row_model: ClassVar[type[CrateDeliveryNoteContent | CrateContentInvoiceReseller]]
    document_model: ClassVar[type[DeliveryNoteReseller | InvoiceReseller]]
    document_field: ClassVar[str]
    document_label: ClassVar[str]
    document_not_found: ClassVar[type[JasminError]]
    missing_required: ClassVar[type[JasminError]]
    write_request_serializer: ClassVar[type[drf_serializers.Serializer]]
    finalized_code: ClassVar[str]

    def document_extras(self, document: Any) -> dict[str, Any]:
        raise NotImplementedError

    def document_date(self, document: Any) -> datetime.date:
        raise NotImplementedError

    @property
    def document_id_param(self) -> str:
        return f"{self.document_field}_id"

    def get_queryset(self) -> QuerySet:
        return self.row_model.objects.select_related("crate_type", self.document_field)

    def _rows(self, document: Any, crate_type: Crate) -> _DocumentCrateRows:
        return _DocumentCrateRows(
            self.row_model, self.document_field, document, crate_type
        )

    def _open_document(self, document_id: Any) -> Any:
        document = get_or_404(
            self.document_model,
            document_id,
            self.document_label,
            error_cls=self.document_not_found,
        )
        document.assert_not_finalized(
            label=self.document_label,
            code=self.finalized_code,
        )
        return document

    def _write_target(self, request: Request) -> tuple[Any, Crate]:
        """The open document and the crate type a create or update names.

        An omitted field reports one code for the whole write regardless of
        the verb; ``get_or_404`` answers only for an id that is present but
        unknown."""
        _reject_if_crates_disabled()
        document_id = body(request).get(self.document_id_param)
        crate_type_id = body(request).get("crate_type")
        if not all([document_id, crate_type_id]) or body(request).get("amount") is None:
            raise self.missing_required(
                f"{self.document_id_param}, crate_type and amount are required"
            )
        document = self._open_document(document_id)
        crate_type = get_or_404(
            Crate, crate_type_id, "Crate type", error_cls=CrateNotFound
        )
        return document, crate_type

    def _get_crate_summary(
        self, document: Any, crate_type: Crate, row_pk: str, requested_id: str
    ) -> dict[str, Any]:
        """The crate line holding the row ``row_pk``; a zero line under
        ``requested_id`` when there is none."""
        extras = self.document_extras(document)
        rows = self._rows(document, crate_type).queryset().select_related("crate_type")
        line = summarize_crate_line(rows, row_pk, extras=extras)
        if line is not None:
            return line
        placeholder = build_crate_summary_row(
            crate_type_id=str(crate_type.id),
            crate_type_name=crate_type.name,
            amount=0,
            price=0,
            rabatt=0,
            tax_rate=_get_tax_rate(crate_type, self.document_date(document)),
            extras=extras,
        )
        placeholder["id"] = requested_id
        return placeholder

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        params = validate_query_params(request, required=[self.document_id_param])
        document = get_or_404(
            self.document_model,
            params[self.document_id_param],
            self.document_label,
            error_cls=self.document_not_found,
        )
        rows = self.row_model.objects.filter(
            **{self.document_field: document}
        ).select_related("crate_type")
        return Response(
            summarize_crate_items(rows, extras=self.document_extras(document))
        )

    @transaction.atomic
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        document, crate_type = self._write_target(request)
        data = _validated_crate_write(self.write_request_serializer, request)

        # tax_rate is NOT NULL: a row the caller didn't pin a rate for takes the
        # live crate price's rate, then the tenant's, then the crate default.
        requested_tax_rate = data.get("tax_rate")
        if requested_tax_rate is None:
            requested_tax_rate = _get_tax_rate(crate_type, self.document_date(document))
        row = self.row_model.objects.create(
            **{self.document_field: document},
            crate_type=crate_type,
            amount=data["amount"],
            price_per_unit=data.get("price_per_unit"),
            rabatt=data.get("rabatt", 0),
            tax_rate=requested_tax_rate,
            note=data.get("note", ""),
        )
        return Response(
            self._get_crate_summary(document, crate_type, row.pk, crate_line_id([row])),
            status=status.HTTP_201_CREATED,
        )

    @transaction.atomic
    def update(
        self, request: Request, pk: str | None = None, **kwargs: Any
    ) -> Response:
        document, crate_type = self._write_target(request)
        line_id = _crate_line_of_type(pk, crate_type)
        data = _validated_crate_write(self.write_request_serializer, request)

        # An adjustment row the service creates needs a tax rate as well.
        fields = _crate_update_fields(
            data, lambda: _get_tax_rate(crate_type, self.document_date(document))
        )
        row_pk = _write_crate_line(
            self._rows(document, crate_type), line_id, data["amount"], fields
        )
        return Response(
            self._get_crate_summary(document, crate_type, row_pk, str(pk)),
            status=status.HTTP_200_OK,
        )

    @transaction.atomic
    def destroy(
        self, request: Request, pk: str | None = None, **kwargs: Any
    ) -> Response:
        params = validate_query_params(
            request, optional=[self.document_id_param, "crate_type"]
        )
        document_id = params[self.document_id_param] or body(request).get(
            self.document_id_param
        )
        crate_type_id = params["crate_type"] or body(request).get("crate_type")
        if not document_id or not crate_type_id:
            raise self.missing_required(
                f"{self.document_id_param} and crate_type query parameters are required"
            )
        document = self._open_document(document_id)
        crate_type = get_or_404(
            Crate, crate_type_id, "Crate type", error_cls=CrateNotFound
        )
        _delete_crate_line(
            self._rows(document, crate_type), _crate_line_of_type(pk, crate_type)
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


def _crate_line_schemas(
    *,
    document_param: str,
    write_request: type[drf_serializers.Serializer],
    descriptions: dict[str, str],
) -> dict[str, Any]:
    """The schema of each action of a ``_DocumentCrateLineViewSet``, with the
    ``descriptions`` of ``list``, ``create``, ``update`` and ``destroy``. A
    PATCH runs ``update`` with the same body and answer, so it documents them
    too."""
    write_responses = {
        200: CrateItemSummarySerializer,
        404: ErrorResponseSerializer,
        409: ErrorResponseSerializer,
    }
    return {
        "list": extend_schema(
            parameters=[catalogue_param(document_param, required=True)],
            description=descriptions["list"],
            responses={
                200: CrateItemSummarySerializer(many=True),
                400: ErrorResponseSerializer,
                404: ErrorResponseSerializer,
            },
        ),
        "create": extend_schema(
            description=descriptions["create"],
            request=write_request,
            responses={
                201: CrateItemSummarySerializer,
                404: ErrorResponseSerializer,
                409: ErrorResponseSerializer,
            },
        ),
        "update": extend_schema(
            description=descriptions["update"],
            request=write_request,
            responses=write_responses,
        ),
        "partial_update": extend_schema(
            request=write_request, responses=write_responses
        ),
        "destroy": extend_schema(
            parameters=[
                catalogue_param(document_param, required=True),
                catalogue_param("crate_type", required=True),
            ],
            description=descriptions["destroy"],
            responses={
                204: None,
                400: ErrorResponseSerializer,
                409: ErrorResponseSerializer,
            },
        ),
    }


@extend_schema_view(
    **_crate_line_schemas(
        document_param="delivery_note_id",
        write_request=CrateDeliveryNoteContentWriteRequestSerializer,
        descriptions={
            "list": (
                "List a delivery note's crate lines: one per crate type, price, "
                "rabatt and tax rate, named `{crate type id}_{row id}`."
            ),
            "create": (
                "Add a crate row to a delivery note and answer with the crate line "
                "that holds it."
            ),
            "update": (
                "Set the amount, price, rabatt, tax rate and note of one crate line "
                "of a delivery note, through adjustment entries. The id names the "
                "line."
            ),
            "destroy": (
                "Delete one crate line of a delivery note. The id names the line."
            ),
        },
    )
)
class CrateDeliveryNoteContentViewSet(_DocumentCrateLineViewSet):
    serializer_class = CrateDeliveryNoteContentSerializer
    row_model = CrateDeliveryNoteContent
    document_model = DeliveryNoteReseller
    document_field = "delivery_note"
    document_label = "Delivery note"
    document_not_found = DeliveryNoteNotFound
    missing_required = CrateDeliveryNoteContentMissingRequired
    finalized_code = "delivery_note.already_finalized"
    write_request_serializer = CrateDeliveryNoteContentWriteRequestSerializer

    def document_extras(self, document: DeliveryNoteReseller) -> dict[str, Any]:
        return _delivery_note_extras(document)

    def document_date(self, document: DeliveryNoteReseller) -> datetime.date:
        return date_from_order(document.order)


@extend_schema_view(
    **_crate_line_schemas(
        document_param="invoice_id",
        write_request=CrateInvoiceContentWriteRequestSerializer,
        descriptions={
            "list": (
                "List an invoice's crate lines: one per crate type, price, rabatt "
                "and tax rate, named `{crate type id}_{row id}`."
            ),
            "create": (
                "Add a crate row to an invoice and answer with the crate line that "
                "holds it."
            ),
            "update": (
                "Set the amount, price, rabatt, tax rate and note of one crate line "
                "of an invoice, through adjustment entries. The id names the line."
            ),
            "destroy": "Delete one crate line of an invoice. The id names the line.",
        },
    )
)
class CrateContentInvoiceResellerViewSet(_DocumentCrateLineViewSet):
    serializer_class = CrateContentInvoiceResellerSerializer
    row_model = CrateContentInvoiceReseller
    document_model = InvoiceReseller
    document_field = "invoice"
    document_label = "Invoice"
    document_not_found = InvoiceNotFound
    missing_required = CrateContentInvoiceMissingRequired
    finalized_code = "invoice.already_finalized"
    write_request_serializer = CrateInvoiceContentWriteRequestSerializer

    def document_extras(self, document: InvoiceReseller) -> dict[str, Any]:
        return _invoice_extras(document)

    def document_date(self, document: InvoiceReseller) -> datetime.date:
        # The column is nullable only while an invoice is being built; a
        # saved one carries its date.
        return document.date or timezone.localdate()


# ---------------------------------------------------------------------------
# CrateNetPrice
# ---------------------------------------------------------------------------


@extend_schema_view(
    create=extend_schema(responses=CrateNetPriceSerializer),
    retrieve=extend_schema(responses=CrateNetPriceSerializer),
    update=extend_schema(responses=CrateNetPriceSerializer),
    partial_update=extend_schema(responses=CrateNetPriceSerializer),
)
class CrateNetPriceViewSet(
    CanBeDeletedDestroyMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    """ViewSet for managing crate prices.

    Prices are time-bound with valid_from / valid_until dates. Pass
    ``?current=true`` to filter to the row that's currently valid.
    """

    read_permission = IsStaff
    write_permission = IsOffice
    serializer_class = CrateNetPriceSerializer
    # DELETE enforces the serializer's ``can_be_deleted`` rule: an active price
    # of a crate that is in use is refused.
    not_deletable_error = CrateNetPriceInUse

    @extend_schema(
        parameters=[catalogue_param("crate"), catalogue_param("current")],
        responses=CrateNetPriceSerializer(many=True),
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[CrateNetPrice]:
        queryset = CrateNetPrice.objects.select_related("crate")

        params = validate_query_params(self.request, optional=["crate", "current"])

        crate = params["crate"]
        if crate:
            queryset = queryset.filter(crate_id=crate)

        current = params["current"]
        # Truthiness, not ``is not None``: ``current`` is a strict bool, so
        # ``?current=false`` must NOT restrict to the open record.
        if current:
            queryset = queryset.filter(valid_until__isnull=True)

        # Latest first per crate — modals scroll through price history
        # newest-on-top; crate__name is the secondary group sort.
        return queryset.order_by("-valid_from", "-id")
