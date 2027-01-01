from __future__ import annotations

import logging
from typing import Any

from django.db.models import Prefetch, QuerySet
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.authz.permissions import (
    IsOffice,
    IsOfficeOrCustomer,
    RolePermissionsMixin,
)
from core.pagination import OptionalLimitOffsetPagination
from core.serializers import ErrorResponseSerializer

from ..errors import (
    AccountingEmailMissing,
    InvoiceEInvoiceFailed,
    InvoiceEInvoiceMissing,
)
from ..models import (
    DeliveryNoteContent,
    DeliveryNoteReseller,
    InvoiceReseller,
    InvoiceResellerContent,
)
from ..schemas import catalogue_param
from ..scoping import (
    scope_to_finalized,
    scope_to_reseller,
)
from ..serializers import (
    CreateStornoRequestSerializer,
    DeliveryNoteResellerContentSerializer,
    DeliveryNoteResellerSerializer,
    DocumentSentToResellerSerializer,
    InvoiceResellerContentSerializer,
    InvoiceResellerSerializer,
    InvoiceSentToAccountingSerializer,
)
from ..services import (
    DeliveryNoteService,
    InvoiceService,
)
from ..services.einvoice_upload import validate_finalized_pdf_upload
from ..services.facturx_pdfa3 import (
    FacturxConversionError,
    build_e_invoice_pdf,
    embed_facturx_or_fallback,
)
from ..services.send_failures import (
    file_failure,
    raise_send_failure,
    send_failure,
)
from ..utils.query_params import validate_query_params
from .base_viewsets import (
    OpenDocumentDestroyMixin,
    OpenDocumentLinesMixin,
)

logger = logging.getLogger(__name__)


class InvoiceResellerViewSet(
    OpenDocumentDestroyMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    read_permission = IsOfficeOrCustomer
    write_permission = IsOffice
    pagination_class = OptionalLimitOffsetPagination
    # N+1 lock: every join below is consumed by the serializer.
    #   * ``reseller__contact``        — six get_reseller_* methods
    #   * ``created_by``               — get_created_by_name
    #   * ``cancels_invoice``          — get_cancels_invoice_number
    #   * Prefetch("items", select_related("share_article",
    #             "offer__share_article"),
    #             prefetch_related("delivery_note_contents__delivery_note"))
    #                                  — InvoiceResellerContentSerializer's
    #                                    get_share_article_name reads
    #                                    obj.share_article / obj.offer.
    #                                    share_article; outer serializer's
    #                                    get_corresponding_delivery_notes
    #                                    walks items → delivery_note_contents
    #                                    → delivery_note.
    #   * crate_items__crate_type      — get_crate_items aggregates the
    #                                    prefetched ``obj.crate_items.all()``
    #                                    in Python (do NOT issue a fresh
    #                                    ``.objects.filter(invoice=obj)``
    #                                    here — that would defeat the
    #                                    prefetch).
    # Locked by apps/payments/tests/test_query_count_locks.py.
    queryset = (
        InvoiceReseller.objects.all()
        .select_related(
            "reseller__contact",
            "created_by",
            "cancels_invoice",
        )
        .prefetch_related(
            Prefetch(
                "items",
                queryset=(
                    InvoiceResellerContent.objects.select_related(
                        "share_article", "offer__share_article"
                    )
                    .prefetch_related("delivery_note_contents__delivery_note")
                    .order_by("share_article__name")
                ),
            ),
            "crate_items__crate_type",
            # get_corresponding_delivery_notes walks the crate-line provenance
            # M2M for crate-only invoices — prefetch it so that stays query-free.
            "crate_items__crate_delivery_note_contents__delivery_note",
        )
    )
    serializer_class = InvoiceResellerSerializer

    def get_queryset(self):
        queryset = scope_to_reseller(
            super().get_queryset(), self.request, path="reseller"
        )
        return scope_to_finalized(queryset, self.request, path="is_finalized")

    @extend_schema(
        request={
            "multipart/form-data": {
                "type": "object",
                "properties": {
                    "file": {"type": "string", "format": "binary"},
                    "xml_file": {"type": "string", "format": "binary"},
                },
            }
        },
        responses={
            200: inline_serializer(
                name="InvoiceUploadPdfResponse",
                fields={
                    # ``invoice.file.url`` / ``invoice.xml_file.url`` — media
                    # URLs. ``xml_file`` is only present when an XML companion
                    # was uploaded alongside the PDF.
                    "file": drf_serializers.URLField(),
                    "xml_file": drf_serializers.URLField(required=False),
                },
            )
        },
    )
    @action(detail=True, methods=["post"], url_path="upload_pdf")
    def upload_pdf(self, request: Request, pk: str | None = None) -> Response:
        invoice = self.get_object()
        uploaded_file, uploaded_xml = validate_finalized_pdf_upload(
            invoice, request.FILES, doc_label="Invoice", allow_xml=True
        )

        # When an XML companion is present, post-process the (visual, non-PDF/A)
        # @react-pdf upload into a conformant factur-x PDF/A-3 that carries the
        # XML inside it — one document that is both human- and machine-readable.
        # The raw XML is still stored separately (below) for backward
        # compatibility. Defensive: any conversion failure falls back to storing
        # the un-converted upload, so an invoice upload can never be dropped by
        # the post-process.
        if uploaded_xml is not None:
            uploaded_file = embed_facturx_or_fallback(
                uploaded_file, uploaded_xml, invoice_pk=invoice.pk
            )

        stored = InvoiceService.store_uploaded_pdf(invoice, uploaded_file, uploaded_xml)

        result = {"file": stored.file.url}
        if stored.xml_file:
            result["xml_file"] = stored.xml_file.url
        return Response(result, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Download the invoice as a factur-x (ZUGFeRD) e-invoice PDF",
        responses={
            (200, "application/pdf"): OpenApiTypes.BINARY,
            # ``InvoiceEInvoiceMissing``.
            409: ErrorResponseSerializer,
            # ``InvoiceEInvoiceFailed``.
            500: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["get"], url_path="e_invoice_pdf")
    def e_invoice_pdf(self, request: Request, pk: str | None = None) -> HttpResponse:
        invoice = self.get_object()
        if not invoice.file or not invoice.xml_file:
            raise InvoiceEInvoiceMissing(
                "The invoice has no stored PDF and XML yet — upload them first."
            )
        try:
            with invoice.file.open("rb") as pdf, invoice.xml_file.open("rb") as xml:
                pdf_bytes, xml_bytes = pdf.read(), xml.read()
        except FileNotFoundError as exc:
            logger.error("stored invoice file missing for invoice %s", invoice.pk)
            raise InvoiceEInvoiceMissing("A stored invoice file is missing.") from exc
        try:
            content = build_e_invoice_pdf(pdf_bytes, xml_bytes)
        except FacturxConversionError as exc:
            logger.warning("e-invoice build failed for invoice %s: %s", invoice.pk, exc)
            raise InvoiceEInvoiceFailed(
                "The e-invoice PDF could not be built from the stored files."
            ) from exc
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="e-invoice.pdf"'
        return response

    @extend_schema(
        request=None,
        responses={
            200: DocumentSentToResellerSerializer,
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="send_to_reseller")
    def send_to_reseller(self, request: Request, pk: str | None = None) -> Response:
        """Send the invoice PDF to the reseller's ``invoice_email``, the first
        time or again.

        400 when it can't be sent: not finalized, no PDF, no address, or the
        reseller takes invoices on paper only. 200 with ``sent: false`` when
        the email did not go out: the mail server refused it (its EmailLog row
        has the error), or the tenant has no SMTP host, or the PDF or template
        could not be loaded (logged server-side).
        """
        invoice = self.get_object()
        raise_send_failure(send_failure(invoice, invoice.reseller))

        sent = InvoiceService.send_to_reseller(invoice)
        invoice.refresh_from_db(fields=["has_been_sent_to_reseller_at"])
        return Response(
            DocumentSentToResellerSerializer(
                {
                    "sent": sent,
                    "has_been_sent_to_reseller_at": (
                        invoice.has_been_sent_to_reseller_at
                    ),
                }
            ).data
        )

    @extend_schema(
        request=None,
        responses={
            200: InvoiceSentToAccountingSerializer,
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="send_to_accounting")
    def send_to_accounting(self, request: Request, pk: str | None = None) -> Response:
        """Send the invoice PDF (and its XML) to the tenant's
        ``accounting_email``, the first time or again.

        400 when it can't be sent: not finalized, no PDF, or no accounting
        address configured. 200 with ``sent: false`` when the email did not go
        out, for the reasons ``send_to_reseller`` lists.
        """
        invoice = self.get_object()
        raise_send_failure(file_failure(invoice))
        if InvoiceService.accounting_recipient() is None:
            raise AccountingEmailMissing("No accounting_email configured.")

        sent = InvoiceService.send_to_accounting(invoice)
        invoice.refresh_from_db(fields=["has_been_sent_to_accounting_at"])
        return Response(
            InvoiceSentToAccountingSerializer(
                {
                    "sent": sent,
                    "has_been_sent_to_accounting_at": (
                        invoice.has_been_sent_to_accounting_at
                    ),
                }
            ).data
        )

    @extend_schema(
        request=CreateStornoRequestSerializer,
        responses={
            201: InvoiceResellerSerializer,
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="create_storno")
    def create_storno(self, request: Request, pk: str | None = None) -> Response:
        invoice = self.get_object()
        serializer = CreateStornoRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data["reason"]
        # A model ``full_clean()`` failure inside ``create_storno`` raises a
        # Django ``ValidationError``, which ``core.exception_handler`` already
        # renders as a canonical 400 ``{code, message}``, so no manual ``except``
        # is needed here. Domain errors (JasminError) propagate with their own status.
        storno = InvoiceService.create_storno(invoice, reason=reason, user=request.user)
        return Response(
            self.get_serializer(storno).data, status=status.HTTP_201_CREATED
        )


class InvoiceResellerContentViewSet(
    OpenDocumentLinesMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    read_permission = IsOfficeOrCustomer
    write_permission = IsOffice
    serializer_class = InvoiceResellerContentSerializer
    document_field = "invoice"

    @extend_schema(parameters=[catalogue_param("invoice_id", required=True)])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[InvoiceResellerContent]:
        # On ``list`` the ``invoice_id`` filter is REQUIRED — a bare GET would
        # otherwise return every content row in the tenant. Detail routes
        # (retrieve / update / destroy) address a single row by pk and don't
        # carry the query param, so the filter is optional there.
        required = ["invoice_id"] if self.action == "list" else []
        optional = [] if self.action == "list" else ["invoice_id"]
        params = validate_query_params(
            self.request, required=required, optional=optional
        )
        queryset = (
            InvoiceResellerContent.objects
            # N+1 lock: the serializer's ShareArticleResolutionMixin reads
            # ``obj.share_article`` / ``obj.offer.share_article`` and
            # DifferenceTrackingMixin._diff_disabled reads ``obj.invoice`` per
            # row; ``fields="__all__"`` also serializes the
            # ``delivery_note_contents`` M2M (one query/row without a prefetch).
            .select_related("share_article", "offer__share_article", "invoice")
            .prefetch_related("delivery_note_contents")
            .order_by("share_article__name")
        )
        invoice_id = params["invoice_id"]
        if invoice_id:
            queryset = queryset.filter(invoice_id=invoice_id)
        own = scope_to_reseller(queryset, self.request, path="invoice__reseller")
        return scope_to_finalized(own, self.request, path="invoice__is_finalized")


class DeliveryNoteResellerViewSet(
    OpenDocumentDestroyMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    read_permission = IsOfficeOrCustomer
    write_permission = IsOffice
    # N+1 lock: every join below is consumed by the serializer.
    #   * ``order__reseller__contact`` — six get_reseller_* methods +
    #                                    get_order_number / _date / _prefix
    #   * ``created_by``               — get_created_by_name
    #   * Prefetch("items", select_related("share_article",
    #             "offer__share_article"))
    #                                  — DeliveryNoteResellerContentSerializer's
    #                                    get_share_article_name reads
    #                                    obj.share_article / obj.offer.
    #                                    share_article.
    #   * crate_items__crate_type      — get_crate_items aggregates the
    #                                    prefetched ``obj.crate_items.all()``
    #                                    in Python.
    # Locked by apps/payments/tests/test_query_count_locks.py.
    queryset = (
        DeliveryNoteReseller.objects.all()
        .select_related(
            "order__reseller__contact",
            "created_by",
        )
        .prefetch_related(
            Prefetch(
                "items",
                queryset=DeliveryNoteContent.objects.select_related(
                    "share_article", "offer__share_article"
                ).order_by("share_article__name"),
            ),
            "crate_items__crate_type",
        )
    )
    serializer_class = DeliveryNoteResellerSerializer

    def get_queryset(self):
        queryset = scope_to_reseller(
            super().get_queryset(), self.request, path="order__reseller"
        )
        return scope_to_finalized(queryset, self.request, path="is_finalized")

    @extend_schema(
        request={
            "multipart/form-data": {
                "type": "object",
                "properties": {
                    "file": {"type": "string", "format": "binary"},
                },
            }
        },
        responses={
            200: inline_serializer(
                name="DeliveryNoteUploadPdfResponse",
                # ``delivery_note.file.url`` — the uploaded PDF's media URL.
                fields={"file": drf_serializers.URLField()},
            )
        },
    )
    @action(detail=True, methods=["post"], url_path="upload_pdf")
    def upload_pdf(self, request: Request, pk: str | None = None) -> Response:
        delivery_note = self.get_object()
        uploaded_file, _ = validate_finalized_pdf_upload(
            delivery_note, request.FILES, doc_label="Delivery note"
        )
        stored = DeliveryNoteService.store_uploaded_pdf(delivery_note, uploaded_file)
        return Response({"file": stored.file.url}, status=status.HTTP_200_OK)

    @extend_schema(
        request=None,
        responses={
            200: DocumentSentToResellerSerializer,
            400: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="send_to_reseller")
    def send_to_reseller(self, request: Request, pk: str | None = None) -> Response:
        """Manually send the DN PDF to the reseller's invoice_email.

        Mirrors the InvoiceService.send_to_reseller flow but is
        explicit-trigger-only (the office decides per-DN). Returns
        200 with ``sent: True`` when the send succeeded, 400 with an
        error message on a precondition failure (not finalized, no
        PDF, no reseller email), or 200 with ``sent: False`` when the
        email did not go out: the mail server refused it (its EmailLog
        row has the error), or the tenant has no SMTP host, or the PDF
        or template could not be loaded (logged server-side).
        """
        delivery_note = self.get_object()

        raise_send_failure(send_failure(delivery_note, delivery_note.order.reseller))

        sent = DeliveryNoteService.send_to_reseller(delivery_note)
        # Refresh from DB to pick up the timestamp if the service
        # flipped it. ``sent`` already reflects success-of-send; the
        # timestamp is just for the response payload.
        delivery_note.refresh_from_db(fields=["has_been_sent_to_reseller_at"])
        return Response(
            DocumentSentToResellerSerializer(
                {
                    "sent": bool(sent),
                    "has_been_sent_to_reseller_at": (
                        delivery_note.has_been_sent_to_reseller_at
                    ),
                }
            ).data
        )


class DeliveryNoteResellerContentViewSet(
    OpenDocumentLinesMixin, RolePermissionsMixin, viewsets.ModelViewSet
):
    read_permission = IsOfficeOrCustomer
    write_permission = IsOffice
    serializer_class = DeliveryNoteResellerContentSerializer
    document_field = "delivery_note"

    @extend_schema(parameters=[catalogue_param("delivery_note_id", required=True)])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[DeliveryNoteContent]:
        # On ``list`` the ``delivery_note_id`` filter is REQUIRED — a bare GET
        # would otherwise return every content row in the tenant. Detail routes
        # (retrieve / update / destroy) address a single row by pk and don't
        # carry the query param, so the filter is optional there.
        required = ["delivery_note_id"] if self.action == "list" else []
        optional = [] if self.action == "list" else ["delivery_note_id"]
        params = validate_query_params(
            self.request, required=required, optional=optional
        )
        queryset = (
            DeliveryNoteContent.objects
            # N+1 lock: the serializer's ShareArticleResolutionMixin reads
            # ``obj.share_article`` and ``obj.offer.share_article`` per row.
            .select_related("share_article", "offer__share_article").order_by(
                "share_article__name"
            )
        )
        delivery_note_id = params["delivery_note_id"]
        if delivery_note_id:
            queryset = queryset.filter(delivery_note_id=delivery_note_id)
        own = scope_to_reseller(
            queryset, self.request, path="delivery_note__order__reseller"
        )
        return scope_to_finalized(own, self.request, path="delivery_note__is_finalized")
