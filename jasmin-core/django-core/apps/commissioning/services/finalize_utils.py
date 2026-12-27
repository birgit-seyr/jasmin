"""Shared finalization helpers."""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Manager, QuerySet

from core.db_locks import acquire_advisory_xact_lock
from core.errors import NotFoundError

from ..errors import DeliveryNoteNotFound, InvoiceNotFound
from ..models import DeliveryNoteReseller, InvoiceReseller


def lock_invoice_numbers() -> None:
    """Take the invoice sequence's lock until the transaction ends.

    It comes before the delivery notes' and the orders' sequences, so a request
    that creates or finalizes delivery notes on its way to an invoice takes it
    before the first of them, outside any savepoint that could give it back.
    """
    acquire_advisory_xact_lock(InvoiceReseller()._advisory_lock_key())


def lock_open_document(document: DeliveryNoteReseller | InvoiceReseller) -> None:
    """Lock the row of ``document``, bring the instance up to it, and refuse a
    finalized one. For finalizing it, writing its lines and deleting it.

    Finalizing holds the row from before it reads the lines until it commits,
    and every write of a line holds it too: a line is either part of what is
    finalized (and hashed), or its write finds the document finalized. The
    protection triggers can't see to that, as they don't fire on an INSERT.

    The numbering sequences' advisory locks come before this row, as in
    ``order_content_locks``. The lock lasts until the caller's transaction ends,
    so the caller must run in one.
    """
    not_found: type[NotFoundError]
    rows: QuerySet[Any] = type(document).objects.select_for_update()
    if isinstance(document, InvoiceReseller):
        label, code = "Invoice", "invoice.already_finalized"
        not_found = InvoiceNotFound
    else:
        label, code = "Delivery note", "delivery_note.already_finalized"
        not_found = DeliveryNoteNotFound
    try:
        document.refresh_from_db(from_queryset=rows)
    except ObjectDoesNotExist as exc:
        raise not_found(
            f"{label} was deleted meanwhile.", details={"id": document.pk}
        ) from exc
    document.assert_not_finalized(label=label, code=code)


def finalize_children(
    *querysets: Manager | QuerySet,
    user=None,
) -> None:
    """Finalize all un-finalized objects in the given querysets.

    No ``is_finalized`` pre-check here — that would be a check-then-call TOCTOU
    (the child can be finalized by another request between the read and the
    call). ``finalize()`` owns the decision atomically: it locks the row and
    re-checks under the lock, returning ``False`` (a no-op) for an already
    finalized child. So calling it unconditionally is both correct and
    race-safe.
    """
    for qs in querysets:
        for child in qs.all():
            child.finalize(user=user)
