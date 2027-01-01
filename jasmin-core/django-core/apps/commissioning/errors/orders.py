"""Errors of resellers, orders, delivery notes and invoices."""

from __future__ import annotations

from core.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    InternalError,
    NotFoundError,
)

# --------------------------------------------------------------------------- #
# Resellers                                                                    #
# --------------------------------------------------------------------------- #


class ResellerNotFound(NotFoundError):
    code = "reseller.not_found"


class ResellerEmailMissing(BadRequestError):
    """A document could not be sent because the reseller has no
    ``invoice_email`` configured."""

    code = "reseller.email_missing"


class ResellerInvoiceEmailDisabled(BadRequestError):
    """An invoice could not be sent to the reseller because the reseller takes
    invoices on paper only (``invoice_via_email`` is off)."""

    code = "reseller.invoice_email_disabled"


class AccountingEmailMissing(BadRequestError):
    """An invoice could not be sent to accounting because the tenant has no
    ``accounting_email`` configured."""

    code = "accounting.email_missing"


class OfferGroupCannotDeleteDefault(ConflictError):
    """The tenant's default offer group is protected — it is seeded per tenant,
    pre-selected for new resellers, and must always persist."""

    code = "offer_group.cannot_delete_default"


class OfferGroupNameUnknown(BadRequestError):
    """An imported reseller row names an offer group no offer group carries."""

    code = "offer_group.name_unknown"


class OfferGroupNameAmbiguous(BadRequestError):
    """An imported reseller row names an offer group more than one offer group
    carries (names are not unique, and match ignoring case)."""

    code = "offer_group.name_ambiguous"


class OfferAmountChanged(ConflictError):
    """A save would set an offer's available amount, but the stored amount is
    no longer the one the client read: orders moved the stock since. The save
    writes nothing, so it can't undo them; reloading shows the current amount,
    which ``details.amount`` also carries."""

    code = "offer.amount_changed"


class OfferAmountPerPuOrdered(ConflictError):
    """A save would change an offer's amount per PU while order lines point at
    it. An order line books its stock with the offer's current factor, so the
    change would give a later edit or delete of a line back a different number
    of PU than the line took."""

    code = "offer.amount_per_pu_ordered"


class OfferAlreadyOrdered(ConflictError):
    """The office asked to delete an offer that order lines point at: deleting
    it would take them along."""

    code = "offer.already_ordered"


class OfferAlreadySent(ConflictError):
    """The office asked to delete an offer whose week has gone out by email to a
    reseller it is for: that reseller may already be looking at it."""

    code = "offer.already_sent"


class OfferPriceMissing(BadRequestError):
    """An offer can't be finalized without a price in the first tier: an order
    that reaches no higher tier would be charged nothing, and without any price
    the offer PDF and the offer email leave the offer out."""

    code = "offer.price_missing"


# --------------------------------------------------------------------------- #
# Orders / delivery notes / invoices                                          #
# --------------------------------------------------------------------------- #


class OrderNotFound(NotFoundError):
    code = "order.not_found"


class OrderDayMissing(BadRequestError):
    """A new order would start without one of its work days: the day was sent
    empty, and the delivery day's order defaults (``OrdersDeliveryDay``) hold
    none to fill it. ``context`` names the day, so the frontend can say which
    one (``errors.order.day_missing_<field>``)."""

    code = "order.day_missing"

    def __init__(self, *, field: str, day_number: int) -> None:
        super().__init__(
            f"The order has no {field}, and no default {field} is set for "
            f"delivery day {day_number}.",
            details={"context": field, "day_number": day_number},
        )


class OrderDayNotOffered(BadRequestError):
    """A customer tried to order for a day their order page's day picker
    doesn't list: one without an order delivery day (``OrdersDeliveryDay``)
    while the farm has set some up, or Sunday while it has none."""

    code = "order.day_not_offered"


class OrderingDeadlinePassed(ConflictError):
    """A customer tried to change their order after the delivery day's ordering
    deadline, when their order page shows it closed. Only office staff may
    change it then."""

    code = "order.ordering_deadline_passed"


class OrderContentNotFound(NotFoundError):
    code = "order_content.not_found"


class OrderContentChanged(ConflictError):
    """A write of an order line found the line on another offer each time it
    locked the offer it had looked up, so it stops rather than move the stock
    of an offer the line may no longer order from. Another write moved the
    line in the meantime; reloading shows its offer."""

    code = "order_content.changed"


class OrderContentOfferRequired(ForbiddenError):
    """A customer's new order line must order an offer. A free
    ``share_article`` line has no offer, so it would skip the stock check and
    the offer group's offer set; only office staff may add one."""

    code = "order_content.offer_required"


class OrderContentOfferNotInOfferGroup(ForbiddenError):
    """A customer tried to order an offer outside their own reseller's offer
    group (or their reseller has no offer group, so no offer is theirs)."""

    code = "order_content.offer_not_in_offer_group"


class OrderContentItemChangeForbidden(ForbiddenError):
    """A customer tried to re-point an existing order line at another offer or
    article. Nobody may change a line's offer (stock was reserved on it, see
    ``OrderContentOfferChangeRefused``), and only office staff its article."""

    code = "order_content.item_change_forbidden"


class OrderContentOfferChangeRefused(ConflictError):
    """An update tried to move an order line to another offer. The line's
    amount is stock taken from its own offer; moving it would have to give that
    back and take it from the other, so the line is deleted and added again
    instead."""

    code = "order_content.offer_change_refused"


class OrderContentOfferNotFinalized(ForbiddenError):
    """A customer tried to order an offer that isn't finalized. A draft's prices
    may still be missing or change, and the server prices a customer's line
    from them; only office staff may order one."""

    code = "order_content.offer_not_finalized"


class OrderContentOfferWeekMismatch(ForbiddenError):
    """A customer tried to order an offer of another year or week than the
    order's. That offer would price the line and give it its stock; only office
    staff may order one."""

    code = "order_content.offer_week_mismatch"


class OrderContentOfficeOnly(ForbiddenError):
    """A customer tried to change or delete what only office staff may: a line
    office staff added that the customer couldn't have ordered (one without an
    offer, or on an offer their order page doesn't list), or a field of their
    own line that the line takes from its offer."""

    code = "order_content.office_only"


class OrderContentAmountNegative(ForbiddenError):
    """A customer tried to set a negative amount on an order line. The line
    would reach the delivery note and the invoice as a credit and hand its PU
    back to the offer's stock; only office staff may set one."""

    code = "order_content.amount_negative"


class OrderableItemReferenceInvalid(BadRequestError):
    """An order / delivery-note / invoice line must reference EXACTLY one item:
    an ``offer`` or a ``share_article``, never both and never neither. A line
    with both is ambiguous about what was sold; one with neither prices at zero
    and prints as an empty position on a legally binding document."""

    code = "orderable_item.reference_invalid"


class InvoiceNotFound(NotFoundError):
    code = "invoice.not_found"


class InvoiceAlreadyPaid(ConflictError):
    """A bulk "mark as paid" leaves an invoice that is already paid as it is."""

    code = "invoice.already_paid"


class InvoiceNotPaid(ConflictError):
    """A bulk "mark as unpaid" leaves an invoice that isn't paid as it is."""

    code = "invoice.not_paid"


class InvoiceCancelledNotPayable(ConflictError):
    """A cancelled invoice is no longer owed, so it can't be marked as paid."""

    code = "invoice.cancelled_not_payable"


class InvoicePriceMissing(BadRequestError):
    """An invoice can't be finalized while an article line has no price: the
    line would be billed at 0. A price of 0 is allowed, it was entered.
    ``context`` picks the text that names the articles
    (``errors.invoice.price_missing_named``)."""

    code = "invoice.price_missing"

    def __init__(self, articles: list[str]) -> None:
        names = ", ".join(articles)
        super().__init__(
            f"The invoice has no price for: {names}. Enter it on the draft invoice.",
            details={"context": "named", "articles": names},
        )


class InvoiceLineHoldsDeliveryNote(ConflictError):
    """A draft invoice's line can't go while it alone links the invoice to a
    delivery note and the lines that stay can't take the link: article lines
    link to article lines, crate lines to crate lines. Unlinked, the delivery
    note would count as not invoiced and could be billed a second time."""

    code = "invoice.line_holds_delivery_note"


class DeliveryNoteNotFound(NotFoundError):
    code = "delivery_note.not_found"


class InvoiceEInvoiceMissing(ConflictError):
    """The invoice has no stored PDF or no stored XML yet, so there is no
    e-invoice to download."""

    code = "invoice.e_invoice_missing"


class InvoiceEInvoiceFailed(InternalError):
    """The stored PDF carries no e-invoice XML and building one from it failed."""

    code = "invoice.e_invoice_failed"


class DeliveryNoteNothingToInvoice(ConflictError):
    """The delivery note has no line an invoice would take over: no article
    lines, and no crate lines or crates kept off documents. An invoice links to
    its delivery note only through its lines, so an empty one could be made
    again and again, each with a number of its own."""

    code = "invoice.nothing_to_invoice"


class OfferGroupNotFound(NotFoundError):
    code = "offer_group.not_found"


class StorageNotFound(NotFoundError):
    code = "storage.not_found"


class StorageAlreadyExists(ConflictError):
    """Another active storage has the same name, ignoring upper and lower case:
    the lists and the stock tell storages apart by name."""

    code = "storage.already_exists"


class CrateNotFound(NotFoundError):
    code = "crate.not_found"


class CrateAlreadyExists(ConflictError):
    """Another active crate has the same name, ignoring upper and lower case:
    orders, delivery notes and invoices tell crates apart by name."""

    code = "crate.already_exists"


class CrateFieldLocked(ConflictError):
    """A crate's name can't change once other rows use it: delivery notes and
    invoices read it from the crate, so the documents already made with it would
    change too."""

    code = "crate.field_locked"


class ResellerFieldLocked(ConflictError):
    """A reseller's or supplier's name and address can't change while the row
    can't be deleted: the rows using it show it by them."""

    code = "reseller.field_locked"


class CrateNetPriceInUse(ConflictError):
    """A crate price that has begun cannot be deleted while its crate is in use
    (offers, crate orders, deliveries, a variation's packing crate) — the same
    rule its serializer's ``can_be_deleted`` reports. A future price stays
    deletable."""

    code = "crate.net_price_in_use"


class CrateNetPriceEnded(ConflictError):
    """A crate price whose period has ended can't change once its crate is in
    use: a crate line made for one of those dates reads it."""

    code = "crate.net_price_ended"


class CrateLineOfferBound(ConflictError):
    """A write to an order's crate line would lower or delete the deposit
    crates that come with its order lines. Those crates follow their order
    line, which sets them anew whenever it is saved, so the office changes the
    order line instead. ``details.offer_bound_amount`` is how many crates of
    the line come with order lines."""

    code = "crate_line.offer_bound"


class CrateLineOfferBoundFields(ConflictError):
    """A write to an order's crate line would change the price, rabatt or note
    of the deposit crates that come with its order lines. The order line
    rebuilds those rows at the crate's dated price, with no rabatt and no
    note, whenever it is saved, so the change would not last. A note goes on
    the crates added directly to the order, so it is refused only when none of
    those remain after the write. ``details.offer_bound_amount`` is how many
    crates of the line come with order lines."""

    code = "crate_line.offer_bound_fields"


class CratesDisabledOnDocuments(BadRequestError):
    """A crate write was attempted while the tenant keeps crates OFF documents
    (``crates_should_be_on_documents=False``): crates are neither priced nor put
    on orders / delivery notes / invoices for such tenants."""

    code = "crates.disabled_on_documents"


class CrateDeliveryNoteContentMissingRequired(BadRequestError):
    """A crate delivery-note-content write is missing one of
    ``delivery_note_id`` / ``crate_type`` / ``amount``."""

    code = "crate_delivery_note_content.missing_required"


class CrateContentInvoiceMissingRequired(BadRequestError):
    """A crate invoice-content write is missing one of
    ``invoice_id`` / ``crate_type`` / ``amount``."""

    code = "crate_content_invoice.missing_required"


class InventoryEntryNotFound(NotFoundError):
    """No INVENTORY movement exists for the requested composite ID."""

    code = "inventory_entry.not_found"


class RequiredFieldMissing(BadRequestError):
    code = "required_field.missing"


class DocumentDateRequired(BadRequestError):
    """A legal document (delivery note / invoice) was saved without a date.

    The service layer normally resolves the date via ``coerce_document_date``
    (explicit → fallback_date → derived from the order's ISO week).
    Reaching ``save()`` with ``date=None`` means a caller bypassed that
    resolution — refuse loudly instead of silently dating the document
    "today", which is a GoBD / UStG audit hazard.
    """

    code = "document.date_required"
