"""Reading a stock count request: the entry its composite id names and the
counted amount its body carries."""

from __future__ import annotations

from decimal import Decimal

from rest_framework.request import Request

from apps.shared.request_utils import body

from ..errors import CommissioningError, InvalidAmount
from .composite_id_utils import parse_composite_id
from .dynamic_keys import parse_amount_cell
from .read_only_week import refuse_read_only_week


def writable_composite_id(composite_id: str) -> dict:
    """Parse a stock count's composite id, refusing a week the stock count page
    shows read-only (``PastWeekError``, 409).

    ``CompositeIdInvalid`` (a canonical 400) propagates, no re-wrap.
    """
    parsed = parse_composite_id(composite_id, code="stock.invalid_composite_id")
    refuse_read_only_week(parsed["year"], parsed["delivery_week"])
    return parsed


def parse_counted_amount(request: Request) -> Decimal | None:
    """Parse the absolute counted value out of an INVENTORY PATCH body.

    ``None`` means the body carries no ``amount`` at all — a metadata-only
    PATCH, which leaves the stored count alone. The bound and the rounding to
    three decimals are those of the ``counted_amount`` column.
    """
    raw = body(request).get("amount")
    if raw is None:
        return None
    try:
        amount = parse_amount_cell(raw, field="amount", max_digits=10)
    except InvalidAmount as exc:
        raise CommissioningError(
            "Amount must be a number below 10,000,000",
            field="amount",
            code="stock.amount_not_number",
        ) from exc
    if amount < 0:
        raise CommissioningError(
            "Amount must be non-negative",
            field="amount",
            code="stock.amount_negative",
        )
    return amount
