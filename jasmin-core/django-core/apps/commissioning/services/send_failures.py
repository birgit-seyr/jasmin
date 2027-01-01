"""Why an entry of a bulk email send didn't go out."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.db import models

from apps.shared.host_capabilities import has_email_records

from ..errors import (
    DocumentNotFinalized,
    DocumentPdfMissing,
    ResellerEmailMissing,
    ResellerInvoiceEmailDisabled,
)
from ..models import DeliveryNoteReseller, InvoiceReseller, Order, Reseller


class SendFailure(models.TextChoices):
    """The value is the code the browser translates
    (``job_progress.reasons.<code>``), the label the text for a client that
    doesn't know the code."""

    ORDER_NOT_FOUND = "order_not_found", "Order not found"
    NO_DELIVERY_NOTE = "no_delivery_note", "No delivery note found for this order"
    NO_INVOICE = "no_invoice", "No invoice found for this delivery note"
    DELIVERY_NOTE_NOT_FINALIZED = (
        "delivery_note_not_finalized",
        "Delivery note is not finalized",
    )
    INVOICE_NOT_FINALIZED = "invoice_not_finalized", "Invoice is not finalized"
    INVOICE_CANCELLED = "invoice_cancelled", "Invoice has been cancelled"
    INVOICE_PAID = "invoice_paid", "Invoice has already been paid"
    PDF_MISSING = "pdf_missing", "PDF not yet uploaded"
    NO_EMAIL_ADDRESS = "no_email_address", "No email address found for reseller"
    PAPER_INVOICES_ONLY = (
        "paper_invoices_only",
        "Reseller takes invoices on paper only",
    )
    NOT_IN_OFFER_GROUP = "not_in_offer_group", "Reseller not in this offer group"
    NO_OFFERS = "no_offers", "No offers found for this week"
    NO_OFFER_FOR_RESELLER = (
        "no_offer_for_reseller",
        "No finalized offer with a price for this reseller",
    )
    OFFER_PDF_MISSING = (
        "offer_pdf_missing",
        "The offer PDF is missing: reload the page and send again",
    )
    NOT_SENT_CHECK_LOG = (
        "not_sent_check_log",
        "The email could not be sent — check the email log and the mail server "
        "settings.",
    )
    NOT_SENT_CHECK_SERVER = (
        "not_sent_check_server",
        "The email could not be sent — check the mail server settings.",
    )

    @classmethod
    def not_sent(cls) -> SendFailure:
        """The email didn't go out. The email log says why, where the deployment
        keeps one and the send got as far as the mail server."""
        return (
            cls.NOT_SENT_CHECK_LOG if has_email_records() else cls.NOT_SENT_CHECK_SERVER
        )

    def row_fields(self) -> dict[str, Any]:
        """What the failure adds to its entry's row in the result."""
        return {"error": self.label, "error_code": self.value, "success": False}


def file_failure(
    document: InvoiceReseller | DeliveryNoteReseller,
) -> SendFailure | None:
    """Why ``document`` has nothing to attach: an email carries the finalized
    PDF."""
    if not document.is_finalized:
        return (
            SendFailure.INVOICE_NOT_FINALIZED
            if isinstance(document, InvoiceReseller)
            else SendFailure.DELIVERY_NOTE_NOT_FINALIZED
        )
    if not document.file:
        return SendFailure.PDF_MISSING
    return None


def recipient_failure(
    document: InvoiceReseller | DeliveryNoteReseller, reseller: Reseller
) -> SendFailure | None:
    """Why ``reseller`` doesn't get ``document`` by email. Delivery notes go to
    the invoice address too; "on paper only" is about invoices."""
    if not reseller.invoice_email:
        return SendFailure.NO_EMAIL_ADDRESS
    if isinstance(document, InvoiceReseller) and not reseller.invoice_via_email:
        return SendFailure.PAPER_INVOICES_ONLY
    return None


def send_failure(
    document: InvoiceReseller | DeliveryNoteReseller, reseller: Reseller
) -> SendFailure | None:
    """Why ``document`` can't be emailed to ``reseller``, or ``None`` when it
    can."""
    return file_failure(document) or recipient_failure(document, reseller)


def raise_send_failure(failure: SendFailure | None) -> None:
    """Refuse the send of a single document for ``failure``, if there is one."""
    match failure:
        case SendFailure.INVOICE_NOT_FINALIZED:
            raise DocumentNotFinalized("Invoice must be finalized before sending.")
        case SendFailure.DELIVERY_NOTE_NOT_FINALIZED:
            raise DocumentNotFinalized(
                "Delivery note must be finalized before sending."
            )
        case SendFailure.PDF_MISSING:
            raise DocumentPdfMissing(
                "PDF not yet uploaded — finalize and upload first."
            )
        case SendFailure.NO_EMAIL_ADDRESS:
            raise ResellerEmailMissing("Reseller has no invoice_email configured.")
        case SendFailure.PAPER_INVOICES_ONLY:
            raise ResellerInvoiceEmailDisabled("Reseller takes invoices on paper only.")


def order_send_failure(order: Order, failure: SendFailure) -> dict[str, Any]:
    return {
        "order_id": str(order.id),
        "order_number": order.full_number,
        **failure.row_fields(),
    }


def orders_not_found(
    order_ids: Iterable[str], orders: Iterable[Order]
) -> list[dict[str, Any]]:
    """A row for each of ``order_ids`` that none of ``orders`` has, such as an
    order deleted since it was selected."""
    found = {str(order.id) for order in orders}
    return [
        {
            "order_id": str(order_id),
            "order_number": None,
            **SendFailure.ORDER_NOT_FOUND.row_fields(),
        }
        for order_id in order_ids
        if str(order_id) not in found
    ]
