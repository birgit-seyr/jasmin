"""The free text on a reseller's documents and purchases, and the copies of its
order lines' notes on the planned and documented amounts.

The erasure, its preview, the nightly sweep and the replay after a restore all
find the rows through :func:`reseller_document_notes`.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Exists, F, Model, OuterRef, Q, QuerySet

from apps.commissioning.models import (
    AdditionalTheoreticalCleanAmount,
    AdditionalTheoreticalHarvest,
    AdditionalTheoreticalPurchase,
    AdditionalTheoreticalWashAmount,
    CrateContentInvoiceReseller,
    CrateDeliveryNoteContent,
    CrateOrderContent,
    DeliveryNoteContent,
    Harvest,
    InvoiceReseller,
    InvoiceResellerContent,
    MovementShareArticle,
    Order,
    OrderContent,
    Purchase,
    Reseller,
    TheoreticalCleanAmount,
    TheoreticalHarvest,
    TheoreticalPurchase,
    TheoreticalWashAmount,
)
from apps.commissioning.services.documentation_service import SLOT_FIELDS

from ..field_classes import get_classification


def _copied_from(planned: type[Model], customers: QuerySet[Reseller]) -> Q:
    """The rows whose note is the note of an order line of ``customers``
    ``planned`` on the same slot, unless another source there has that text
    too."""
    text = OuterRef("note")
    slot = planned._base_manager.filter(
        **{field: OuterRef(field) for field in SLOT_FIELDS}
    )
    theirs = Q(order_content__order__reseller__in=customers)
    others = slot.filter(
        Q(share_content__note=text) | Q(order_content__note=text)
    ).exclude(theirs)
    return Q(Exists(slot.filter(theirs, order_content__note=text))) & ~Q(Exists(others))


def reseller_document_notes(
    customers: QuerySet[Reseller], suppliers: QuerySet[Reseller]
) -> list[QuerySet[Any]]:
    """The rows carrying a note that goes with these resellers, one queryset per
    model classified with a ``note``.

    Of ``customers``: their orders, delivery notes and invoices with the
    article and crate lines, the planned amounts of their order lines, and the
    copies of a line's note on the other amounts of its slot. Of ``suppliers``:
    the documented, planned and additional purchases from them. The stock
    movement of a harvest or purchase goes with it.
    """
    by_order = Q(order__reseller__in=customers)
    by_order_line = Q(order_content__order__reseller__in=customers)
    by_delivery_note = Q(delivery_note__order__reseller__in=customers)
    by_invoice = Q(invoice__reseller__in=customers)

    copied_harvest = _copied_from(TheoreticalHarvest, customers)
    copied_wash = _copied_from(TheoreticalWashAmount, customers)
    copied_clean = _copied_from(TheoreticalCleanAmount, customers)
    copied_purchase = _copied_from(TheoreticalPurchase, customers)
    by_supplier = Q(seller__in=suppliers)
    # A planned purchase takes its note from its share or order line, and gets
    # it from there again when it is rebuilt.
    of_own_line = Q(share_content__note=F("note")) | Q(order_content__note=F("note"))

    # A copy is found through the text of its order line, and a movement through
    # its harvest or purchase: the movements come first, every copy before
    # ``OrderContent``.
    rows_of: list[tuple[type[Model], Q]] = [
        (
            MovementShareArticle,
            Q(harvest__in=Harvest._base_manager.filter(copied_harvest))
            | Q(
                purchase__in=Purchase._base_manager.filter(
                    copied_purchase | by_supplier
                )
            ),
        ),
        (Harvest, copied_harvest),
        (Purchase, copied_purchase | by_supplier),
        (AdditionalTheoreticalHarvest, copied_harvest),
        (AdditionalTheoreticalPurchase, copied_purchase | by_supplier),
        (AdditionalTheoreticalWashAmount, copied_wash),
        (AdditionalTheoreticalCleanAmount, copied_clean),
        (TheoreticalHarvest, by_order_line | copied_harvest),
        (
            TheoreticalPurchase,
            by_order_line | copied_purchase | (by_supplier & ~of_own_line),
        ),
        (TheoreticalWashAmount, by_order_line | copied_wash),
        (TheoreticalCleanAmount, by_order_line | copied_clean),
        (Order, Q(reseller__in=customers)),
        (OrderContent, by_order),
        # A crate row of an order hangs off the order itself when the
        # office added it, or off the order line whose offer brought it.
        (CrateOrderContent, by_order | by_order_line),
        (DeliveryNoteContent, by_delivery_note),
        (CrateDeliveryNoteContent, by_delivery_note),
        (InvoiceReseller, Q(reseller__in=customers)),
        (InvoiceResellerContent, by_invoice),
        (CrateContentInvoiceReseller, by_invoice),
    ]
    return [
        model._base_manager.filter(rows).exclude(note__isnull=True).exclude(note="")
        for model, rows in rows_of
    ]


def clear_reseller_document_notes(
    customers: QuerySet[Reseller], suppliers: QuerySet[Reseller]
) -> int:
    """Clear the notes :func:`reseller_document_notes` finds; returns how many
    rows had one.

    The plain ``_base_manager`` on purpose: the note of a finalized line
    may only become NULL, which the trigger allows and the models' own
    queryset refuses. It writes no audit-log entry either."""
    cleared = 0
    for rows in reseller_document_notes(customers, suppliers):
        _, replacement = get_classification(rows.model._meta.label)["note"]
        cleared += rows.update(note=replacement)
    return cleared
