"""The receipt a reseller gets when the office marks their invoice as paid."""

from __future__ import annotations

import logging
from typing import Any

from django.db import DatabaseError, transaction

from apps.shared.deferred_email import send_email_best_effort
from apps.shared.display_formats import DisplayFormats
from apps.shared.host_capabilities import has_email_records
from apps.shared.tenant_urls import tenant_name
from core.errors import JasminError
from core.tenant_db import connection

from ..models import InvoiceReseller
from ..models.choices import CREDIT_NOTE_TYPES
from .bulk_email_direct import one_by_one, send_within_request
from .send_failures import SendFailure

logger = logging.getLogger(__name__)


def queue_payment_receipts(invoice_ids: list[str]) -> list[str]:
    """Send the receipts of invoices just marked as paid: on the worker, since
    the office marks many at once, or within the request where the deployment
    has no background jobs. Returns the ids the request had no time for.

    Call it outside ``transaction.atomic``, once the payment is committed. The
    payment stays recorded whatever happens here, so a failure is logged and
    doesn't fail the request.
    """
    if not invoice_ids:
        return []
    if has_email_records():
        from ..tasks import run_payment_receipt_send

        schema_name = connection.schema_name

        def send() -> None:
            run_payment_receipt_send(schema_name=schema_name, invoice_ids=invoice_ids)

        # Django logs a failing hook by its name, which a ``functools.partial``
        # lacks.
        transaction.on_commit(send, robust=True)
        return []

    try:
        return send_receipts_within_request(invoice_ids)["remaining_ids"]
    except JasminError, DatabaseError, ValueError, TypeError, AttributeError:
        logger.exception("payment_receipt.send_failed invoices=%s", len(invoice_ids))
        return invoice_ids


def send_receipts_within_request(invoice_ids: list[str]) -> dict[str, Any]:
    """Send the receipts until the time for a request is up, see
    ``send_within_request``.

    The lock covers this selection only, unlike that of the other bulk sends: an
    invoice is marked as paid by one request alone, so the receipts of two
    selections never overlap, and the second must not lose its own.
    """
    return send_within_request(
        f"payment_receipt:{invoice_ids[0]}",
        one_by_one(invoice_ids),
        send_payment_receipts,
    )


def send_payment_receipts(invoice_ids: list[str]) -> dict[str, Any]:
    """Email a receipt for each invoice that is still marked as paid. Any other
    one, a draft and a credit note get no receipt and no row.

    Returns ``{total_processed, successful, failed, results, errors}``, the
    shape of the other bulk sends, with one row per invoice.
    """
    formats = DisplayFormats.current()
    invoices = (
        InvoiceReseller.objects.filter(
            pk__in=invoice_ids, is_finalized=True, has_been_paid=True
        )
        .exclude(document_type__in=CREDIT_NOTE_TYPES)
        .select_related("reseller__contact")
    )
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for invoice in invoices:
        row = {"invoice_id": str(invoice.pk), "invoice_number": invoice.full_number}
        try:
            failure = _send_receipt(invoice, formats)
        except DatabaseError, ValueError, TypeError, AttributeError:
            logger.exception("payment_receipt.failed invoice=%s", invoice.pk)
            failure = SendFailure.not_sent()
        if failure is None:
            results.append({**row, "success": True})
        else:
            errors.append({**row, **failure.row_fields()})
    return {
        "total_processed": len(results) + len(errors),
        "successful": len(results),
        "failed": len(errors),
        "results": results,
        "errors": errors,
    }


def _send_receipt(
    invoice: InvoiceReseller, formats: DisplayFormats
) -> SendFailure | None:
    """Email the receipt for ``invoice``; returns why it didn't go out, if so."""
    reseller = invoice.reseller
    if not reseller.invoice_email:
        return SendFailure.NO_EMAIL_ADDRESS
    sent = send_email_best_effort(
        slug="commissioning.invoice_paid",
        to_emails=[reseller.invoice_email],
        context={
            "tenant_name": tenant_name(),
            # ``name`` is None for a contact with no company, first or last name.
            "reseller": {"name": reseller.contact.name or reseller.invoice_name or ""},
            "invoice": {
                "number": invoice.full_number,
                "total": formats.format_money(invoice.sum_brutto),
            },
        },
        related_object_type="invoice",
        related_object_id=str(invoice.pk),
        logger=logger,
        log_error_event="payment_receipt.email_failed",
        log_not_sent_event="payment_receipt.email_not_sent",
        log_ref=f"invoice={invoice.pk}",
    )
    return None if sent else SendFailure.not_sent()
