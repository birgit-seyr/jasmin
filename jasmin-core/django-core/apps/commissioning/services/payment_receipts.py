"""The receipt a reseller gets when the office marks their invoice as paid."""

from __future__ import annotations

import logging
import time

from django.db import transaction

from apps.shared.deferred_email import send_email_best_effort
from apps.shared.display_formats import DisplayFormats
from apps.shared.host_capabilities import has_email_records
from apps.shared.tenant_urls import tenant_name
from core.tenant_db import connection

from ..models import InvoiceReseller
from ..models.choices import CREDIT_NOTE_TYPES
from .bulk_email_direct import SEND_BUDGET_SECONDS

logger = logging.getLogger(__name__)


def queue_payment_receipts(invoice_ids: list[str]) -> None:
    """Send the receipts once the payment is committed: on the worker, since the
    office marks many invoices at once, or within the request where the
    deployment has no background jobs."""
    if not invoice_ids:
        return
    if has_email_records():
        from ..tasks import run_payment_receipt_send

        schema_name = connection.schema_name

        def send() -> None:
            run_payment_receipt_send(schema_name=schema_name, invoice_ids=invoice_ids)

    else:

        def send() -> None:
            send_payment_receipts(invoice_ids, budget_seconds=SEND_BUDGET_SECONDS)

    # The payment is recorded: a failure to queue is logged, not a failed request.
    # Django logs it by the hook's name, which a ``functools.partial`` lacks.
    transaction.on_commit(send, robust=True)


def send_payment_receipts(
    invoice_ids: list[str], *, budget_seconds: float | None = None
) -> int:
    """Email a receipt for each invoice that is still marked as paid, and return
    how many went out. Skipped: a draft, a credit note and a reseller without an
    invoice address. After ``budget_seconds`` the rest is left out, so a request
    doesn't run into the web server's timeout."""
    deadline = None if budget_seconds is None else time.monotonic() + budget_seconds
    formats = DisplayFormats.current()
    invoices = (
        InvoiceReseller.objects.filter(
            pk__in=invoice_ids, is_finalized=True, has_been_paid=True
        )
        .exclude(document_type__in=CREDIT_NOTE_TYPES)
        .select_related("reseller__contact")
    )
    sent = 0
    for invoice in invoices:
        if deadline is not None and time.monotonic() >= deadline:
            logger.warning("payment_receipt.out_of_time sent=%s", sent)
            break
        reseller = invoice.reseller
        if not reseller.invoice_email:
            continue
        sent += send_email_best_effort(
            slug="commissioning.invoice_paid",
            to_emails=[reseller.invoice_email],
            context={
                "tenant_name": tenant_name(),
                # ``name`` is None for a contact with no company, first or last name.
                "reseller": {
                    "name": reseller.contact.name or reseller.invoice_name or ""
                },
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
    return sent
