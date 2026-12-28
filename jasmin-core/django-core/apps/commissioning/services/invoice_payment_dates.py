"""The dates a reseller invoice's payment conditions end on."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING

from django.utils import timezone

from ..models.choices import CREDIT_NOTE_TYPES

if TYPE_CHECKING:
    from ..models import InvoiceReseller, Reseller


def payment_due_date(base: date | None, reseller: Reseller) -> date | None:
    """``base`` plus the reseller's payment terms; ``None`` without a base."""
    if base is None:
        return None
    try:
        terms_days = reseller.get_payment_terms_days()
    except TypeError:
        # The tenant-settings lookup refuses a connection tenant without a
        # ``schema_name``; fall back to the default terms.
        terms_days = 14
    return base + timedelta(days=terms_days)


def early_payment_discount_until(base: date | None, reseller: Reseller) -> date | None:
    """The last day the reseller's Skonto applies to a payment, or ``None``
    when the reseller is offered none."""
    days = reseller.early_payment_discount_days
    if base is None or not reseller.early_payment_discount_percent or days is None:
        return None
    return base + timedelta(days=days)


def stamp_payment_dates(invoice: InvoiceReseller) -> None:
    """Set the dates the invoice states once it is finalized; the caller saves.

    Both run from today, or from the invoice's date when that is later: an
    invoice finalized after its delivery day would otherwise go out with part
    of its terms already used up. A credit note asks for no payment and gets
    neither.
    """
    if invoice.document_type in CREDIT_NOTE_TYPES or invoice.date is None:
        invoice.due_date = None
        invoice.early_payment_discount_until = None
        return
    base = max(invoice.date, timezone.localdate())
    invoice.due_date = payment_due_date(base, invoice.reseller)
    invoice.early_payment_discount_until = early_payment_discount_until(
        base, invoice.reseller
    )
