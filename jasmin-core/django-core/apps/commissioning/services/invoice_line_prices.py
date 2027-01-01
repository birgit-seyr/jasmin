"""The prices an invoice needs before it can be finalized."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models.functions import Coalesce

from ..errors import InvoicePriceMissing
from ..models.choices import CREDIT_NOTE_TYPES

if TYPE_CHECKING:
    from ..models import InvoiceReseller


def refuse_article_lines_without_price(invoice: InvoiceReseller) -> None:
    """Refuse an invoice with an article line that has no price, which would be
    billed at 0. A price of 0 passes.

    A storno or correction mirrors the lines of an issued invoice, which may
    have one without a price, so neither is checked.
    """
    if invoice.document_type in CREDIT_NOTE_TYPES:
        return
    names = invoice.items.filter(price_per_unit__isnull=True).values_list(
        Coalesce("share_article__name", "offer__share_article__name"), flat=True
    )
    articles = sorted({name or "–" for name in names})
    if articles:
        raise InvoicePriceMissing(articles)
