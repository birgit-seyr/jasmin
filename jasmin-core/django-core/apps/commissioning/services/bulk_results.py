"""Shared helpers for the per-order bulk operations (delivery-note / invoice
creation + finalize, invoice reminders).

They live in this neutral service-layer module, not in
``apps.commissioning.views.reseller_views``, because the ``invoice_reminder``
service (run from a Huey task) reuses them — importing them from the view would
invert the service→view dependency direction and pull the whole DRF view module
into a worker dispatch.
"""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError

from core.errors import JasminError

from ..errors import BulkItemFailed
from ..models import Order

logger = logging.getLogger(__name__)


def bulk_item_error(item_id: str, exc: Exception) -> dict[str, str]:
    """The ``error`` and ``code`` of one failed item in a bulk response.

    A ``JasminError`` is a deliberate refusal whose message and code are
    written for the client, so it passes through. So do the messages of a
    Django ``ValidationError``, which a model's ``clean()`` writes for the
    user, under the generic ``validation_error`` code. Any other exception's
    text can carry SQL, constraint names or internal detail: it is logged here
    with the item's id, and the client gets ``BulkItemFailed``'s generic
    message.
    """
    if isinstance(exc, JasminError):
        return {"error": exc.message, "code": exc.code}
    if isinstance(exc, DjangoValidationError):
        message = " ".join(exc.messages)
        logger.info("Bulk item %s refused: %s", item_id, message)
        return {"error": message, "code": "validation_error"}
    logger.error("Bulk item %s failed", item_id, exc_info=exc)
    failed = BulkItemFailed("This item could not be processed.")
    return {"error": failed.message, "code": failed.code}


def format_order_error(
    order: Order, error_msg: str, code: str | None = None
) -> dict[str, Any]:
    """Standard per-order error row for a bulk response."""
    row: dict[str, Any] = {
        "order_id": str(order.id),
        "order_number": order.full_number,
        "error": error_msg,
        "success": False,
    }
    if code:
        row["code"] = code
    return row


def get_delivery_note_or_error(
    order: Order,
) -> tuple[Any, dict[str, Any] | None]:
    """Return ``(delivery_note, None)``, or ``(None, error_dict)`` when the
    order has no delivery note yet."""
    delivery_note = getattr(order, "delivery_note", None)
    if not delivery_note:
        return None, format_order_error(order, "No delivery note found for this order")
    return delivery_note, None
