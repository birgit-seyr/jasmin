"""The reseller customers' orders of a seeded week, for the week's last delivery
day: the reseller-only produce, some of the share produce, a size the shares
don't come in, and a note on some lines and orders."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from isoweek import Week

from apps.commissioning.models import Order, OrderContent
from apps.commissioning.models.choices import (
    ShareOptions,
    UnitOptions,
    VegetableSizeOptions,
)
from apps.commissioning.services.order_content_service import (
    AMOUNT_NOT_SENT,
    OrderContentService,
)

from .catalogue import CUSTOMERS, ORDER_LINE_NOTES, PRODUCE, Produce
from .structure import FarmSetup, last_delivery_day

# What a line orders, in harvest PUs, taking turns.
PU_MULTIPLES = (Decimal("0.5"), Decimal("1"), Decimal("1.5"), Decimal("2"))
NOTE_EVERY_LINES = 5


@dataclass(frozen=True)
class OrderLine:
    customer: int
    produce: Produce
    size: str
    amount: Decimal


def order_sizes(produce: Produce) -> tuple[str, ...]:
    """The sizes the shares and the orders take ``produce`` in."""
    if produce.other_size is None:
        return (VegetableSizeOptions.M,)
    return (VegetableSizeOptions.M, produce.other_size)


def order_week(setup: FarmSetup, week: Week) -> int:
    """The order lines of ``week`` the customers don't have yet; returns how
    many were created."""
    day_number = last_delivery_day(setup.station_days).day_number
    period = {"year": week.year, "delivery_week": week.week, "day_number": day_number}
    existing = set(
        OrderContent.objects.filter(
            order__reseller__in=setup.customers,
            **{f"order__{key}": value for key, value in period.items()},
        ).values_list("order__reseller_id", "share_article_id", "size")
    )
    created = 0
    for index, line in enumerate(_order_lines(len(setup.customers))):
        customer = setup.customers[line.customer]
        article = setup.articles[line.produce.name]
        if (customer.pk, article.pk, line.size) in existing:
            continue
        row = OrderContentService.create_order_with_content_and_crates(
            reseller=customer,
            share_article=article,
            amount=line.amount,
            size=line.size,
            unit=line.produce.unit,
            price_per_unit=line.produce.price,
            **period,
        )
        if index % NOTE_EVERY_LINES == 0:
            OrderContentService.update_order_content(
                row["id"],
                AMOUNT_NOT_SENT,
                note=ORDER_LINE_NOTES[
                    index // NOTE_EVERY_LINES % len(ORDER_LINE_NOTES)
                ],
            )
        created += 1
    for customer, company in zip(setup.customers, CUSTOMERS, strict=True):
        if company.order_note:
            Order.objects.filter(reseller=customer, note__isnull=True, **period).update(
                note=company.order_note
            )
    return created


def _order_lines(customer_count: int) -> list[OrderLine]:
    """Every reseller-only article ordered by two customers; of the harvest
    share's articles every third, the bought-in ones, and those with a second
    size, which a customer orders in that size."""
    reseller_only = [produce for produce in PRODUCE if not produce.in_shares]
    lines = [
        OrderLine(
            (index + turn) % customer_count,
            produce,
            VegetableSizeOptions.M,
            _amount(produce, index + turn),
        )
        for index, produce in enumerate(reseller_only)
        for turn in range(2)
    ]
    in_harvest_shares = [
        produce
        for produce in PRODUCE
        if produce.in_shares and produce.share_option == ShareOptions.HARVEST_SHARE
    ]
    for index, produce in enumerate(in_harvest_shares):
        if produce.other_size or produce.is_purchased or index % 3 == 0:
            lines.append(
                OrderLine(
                    index % customer_count,
                    produce,
                    VegetableSizeOptions.M,
                    _amount(produce, index),
                )
            )
        if produce.other_size:
            lines.append(
                OrderLine(
                    (index + 2) % customer_count,
                    produce,
                    produce.other_size,
                    _amount(produce, index + 1),
                )
            )
    return lines


def _amount(produce: Produce, turn: int) -> Decimal:
    """A share of the article's harvest PU: kilos as they come, pieces and
    bunches whole."""
    amount = produce.per_pu * PU_MULTIPLES[turn % len(PU_MULTIPLES)]
    if produce.unit == UnitOptions.KG:
        return amount
    return max(amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP), Decimal("1"))
