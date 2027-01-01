"""Shared helpers for the error rows of the bulk endpoints (the reseller
documents, the generic finalize, the stock counts).

They live in the service layer, not in one of the view modules, so that no view
module imports another.
"""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError

from core.errors import JasminError

from ..errors import BulkItemFailed, DeliveryNoteNotFound
from ..models import Order

logger = logging.getLogger(__name__)


def bulk_item_error(item_id: str, exc: Exception) -> dict[str, Any]:
    """The ``error`` and ``code`` of one failed item in a bulk response, and the
    ``details`` its translated text needs, if it has any.

    A ``JasminError`` is a deliberate refusal whose message, code and details
    are written for the client, so it passes through. So do the messages of a
    Django ``ValidationError``, which a model's ``clean()`` writes for the
    user, under the generic ``validation_error`` code. Any other exception's
    text can carry SQL, constraint names or internal detail: it is logged here
    with the item's id, and the client gets ``BulkItemFailed``'s generic
    message.
    """
    if isinstance(exc, JasminError):
        item_error: dict[str, Any] = {"error": exc.message, "code": exc.code}
        if exc.details:
            item_error["details"] = exc.details
        return item_error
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
        return None, format_order_error(
            order, "No delivery note found for this order", DeliveryNoteNotFound.code
        )
    return delivery_note, None
