"""The days an order carries besides its delivery day: when its goods are
harvested, washed, cleaned and packed."""

from __future__ import annotations

from typing import Any

from ..errors import OrderDayMissing
from ..models import Order, OrdersDeliveryDay

ORDER_DAY_FIELDS = (
    "harvesting_day",
    "packing_day",
    "washing_day",
    "cleaning_day",
)


def apply_order_days(
    order: Order, *, created: bool, day_number: int, sent: dict[str, Any]
) -> bool:
    """Set the order's days from ``sent``, popping each one off it. Returns
    whether an existing order's days changed: its other lines are then planned
    for the old ones.

    A new order takes the delivery day's order default for a day not sent or
    sent empty. A day left out may stay empty, as a customer's order does (the
    work then falls back to the delivery day); one sent empty must be filled by
    a default, or the order is refused.

    An existing order keeps any day sent empty or left out. While it holds no
    goods yet, as one begun with crates, a day it lacks takes the default: no
    work is planned on its days before the first line, for which this runs. An
    order with goods keeps its empty days, as its work is planned on the
    delivery day.
    """
    if not created:
        lacks_a_day = any(getattr(order, field) is None for field in ORDER_DAY_FIELDS)
        defaults = (
            OrdersDeliveryDay.objects.filter(day_number=day_number).first()
            if lacks_a_day and not order.ordercontent_set.exists()
            else None
        )
        changed = False
        for field in ORDER_DAY_FIELDS:
            value = sent.pop(field, None)
            if value is None and defaults and getattr(order, field) is None:
                value = getattr(defaults, f"default_{field}")
            if value is not None and getattr(order, field) != value:
                setattr(order, field, value)
                changed = True
        if changed:
            order.save()
        return changed

    defaults = OrdersDeliveryDay.objects.filter(day_number=day_number).first()
    for field in ORDER_DAY_FIELDS:
        sent_empty = field in sent and sent[field] is None
        value = sent.pop(field, None)
        if value is None and defaults:
            # OrdersDeliveryDay carries a ``default_<field>`` column for every
            # entry in ``ORDER_DAY_FIELDS``; no safety default — a typo there
            # should crash here rather than silently fall through with ``None``.
            value = getattr(defaults, f"default_{field}")
        if value is None and sent_empty:
            raise OrderDayMissing(field=field, day_number=day_number)
        setattr(order, field, value)
    order.save()
    return False
