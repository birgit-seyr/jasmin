"""The links that tie an invoice to its delivery notes when a line is deleted.

An invoice holds a delivery note through the links of its lines alone, so a line
deleted from a draft passes its notes on to the lines that stay. Without that, a
note whose line was replaced by the right one could be billed a second time.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import prefetch_related_objects

from ..errors import InvoiceLineHoldsDeliveryNote
from .mixin import delete_parent_if_childless

if TYPE_CHECKING:
    from django.db.models import Manager

    from .resellers import (
        CrateContentInvoiceReseller,
        DeliveryNoteReseller,
        InvoiceReseller,
        InvoiceResellerContent,
    )


def _linked_delivery_notes(links: Manager[Any]) -> list[DeliveryNoteReseller]:
    """The distinct delivery notes behind an invoice line's ``links``. A crate
    line of a delivery note may have no note."""
    notes = {
        line.delivery_note_id: line.delivery_note
        for line in links.select_related("delivery_note")
        if line.delivery_note_id is not None
    }
    return list(notes.values())


def _keep_delivery_notes(
    invoice: InvoiceReseller, delivery_notes: list[DeliveryNoteReseller]
) -> None:
    """Link ``delivery_notes`` to the lines ``invoice`` still has.

    An article line can only link a note's article lines and a crate line only
    its crate lines, so both kinds take the notes: whichever kind goes next, the
    other still holds them. Refused when the lines that stay can't hold a note:
    one of articles alone beside crate lines alone, or the other way round.
    """
    article_line = invoice.items.order_by("pk").first()
    crate_line = invoice.crate_items.order_by("pk").first()
    if article_line is None and crate_line is None:
        return
    prefetch_related_objects(delivery_notes, "items", "crate_items")
    for note in delivery_notes:
        articles = note.items.all() if article_line else ()
        crates = note.crate_items.all() if crate_line else ()
        if not articles and not crates:
            raise InvoiceLineHoldsDeliveryNote(
                "Only this line links the invoice to its delivery note."
            )
        if article_line:
            article_line.delivery_note_contents.add(*articles)
        if crate_line:
            crate_line.crate_delivery_note_contents.add(*crates)


@transaction.atomic
def delete_invoice_line(
    line: InvoiceResellerContent | CrateContentInvoiceReseller,
    links: Manager[Any],
    delete: Callable[[], tuple[int, dict[str, int]]],
) -> tuple[int, dict[str, int]]:
    """``delete`` the line and pass the delivery notes behind its ``links`` on;
    an invoice left without lines goes too."""
    invoice = line.invoice
    delivery_notes = _linked_delivery_notes(links)
    result = delete()
    if invoice is not None and delivery_notes:
        _keep_delivery_notes(invoice, delivery_notes)
    delete_parent_if_childless(invoice, ["items", "crate_items"])
    return result
