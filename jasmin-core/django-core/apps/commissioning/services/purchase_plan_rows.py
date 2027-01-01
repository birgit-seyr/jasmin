"""Which purchase summary row shows a slot's plan, and with which amount per
packaging unit.

A weekly slot (article, unit, size and storage) can hold purchases from several
suppliers, one row each. Each planned amount, a ``TheoreticalPurchase`` or an
``AdditionalTheoreticalPurchase``, shows on its own supplier's row, or where
that supplier has none, on the slot's documented purchase, the row the planner
leaves the plan on (``_ensure_purchase_placeholder``). Every other row shows
no plan, so the purchase list asks for each planned amount once. A plan without
a supplier, as an order's is, shows on the slot's row without one, if any.

A row booked as expected can therefore stand beside a purchase from another
supplier; ``bought_elsewhere`` names those.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from apps.shared.money import to_decimal

from ..models import Purchase, ShareArticle
from ..models.choices import UnitOptions

_DEFAULT_AMOUNT_PER_PU_FIELDS: dict[str, str] = {
    UnitOptions.KG: "default_kg_per_pu_purchase",
    UnitOptions.PCS: "default_pieces_per_pu_purchase",
    UnitOptions.BUNCH: "default_bunches_per_pu_purchase",
}


def default_amount_per_pu(article: ShareArticle, unit: str) -> Decimal | None:
    """How much of ``unit`` a packaging unit holds when ``article`` is bought,
    as set on the article; None where nothing or 0 is."""
    field = _DEFAULT_AMOUNT_PER_PU_FIELDS.get(unit)
    default = getattr(article, field) if field else None
    return to_decimal(default) if default else None


def row_amount_per_pu(model: str, entry: Any) -> Decimal | None:
    """The amount per packaging unit ``entry``'s summary row shows: the
    harvest's or purchase's own, for a purchase without one the article's. The
    other models have none."""
    if model not in ("harvest", "purchase"):
        return None
    if model == "harvest" or entry.amount_per_pu:
        return entry.amount_per_pu
    article_default = default_amount_per_pu(entry.share_article, entry.unit)
    return article_default or entry.amount_per_pu


def rows_with_their_plans(
    model: str, group: Mapping[str, Any]
) -> list[tuple[Any, list[Any], list[Any]]]:
    """Each entry of a slot's rows, with the theoretical and the additional
    amounts its row shows: for a purchase, its own part of the slot's plans;
    for every other model, all of them."""
    entries = group["actual_entries"]
    if model != "purchase":
        return [
            (entry, group["theoretical_entries"], group["additional_entries"])
            for entry in entries
        ]
    if not entries:
        return []

    # A documented purchase before an empty row, then in a fixed order, which
    # the rows keep: the purchase list shares a line's stock out in it.
    purchases = sorted(entries, key=lambda row: (row.amount is None, row.pk))
    own_row = {purchase.seller_id: purchase for purchase in reversed(purchases)}
    theoretical: dict[str, list[Any]] = {purchase.pk: [] for purchase in purchases}
    additional: dict[str, list[Any]] = {purchase.pk: [] for purchase in purchases}
    for plans_by_row, plans in (
        (theoretical, group["theoretical_entries"]),
        (additional, group["additional_entries"]),
    ):
        for plan in plans:
            plans_by_row[own_row.get(plan.seller_id, purchases[0]).pk].append(plan)
    return [
        (purchase, theoretical[purchase.pk], additional[purchase.pk])
        for purchase in purchases
    ]


def requested_purchase_rows(
    model: str,
    rows: list[dict[str, Any]],
    *,
    seller: str | None = None,
    single_id: str | None = None,
) -> list[dict[str, Any]]:
    """The purchase rows of ``seller``, or the one row ``single_id`` asks for,
    kept once every row of the slot has its plans. The rows of another
    ``model`` are returned as they are."""
    if model != "purchase":
        return rows
    return [
        row
        for row in rows
        if (single_id is None or row["id"] == single_id)
        and (seller is None or row["seller"] == seller)
    ]


def _weekly_slot(purchase: Purchase) -> tuple[Any, ...]:
    return (
        purchase.year,
        purchase.delivery_week,
        purchase.share_article_id,
        purchase.unit,
        purchase.size,
        purchase.storage_id,
    )


def bought_elsewhere(booked: Sequence[Purchase]) -> list[dict[str, str | None]]:
    """The article and supplier of every documented purchase that shares its
    weekly slot with one of ``booked``, the rows one request booked together,
    without being one of them. A row booked as 0 bought nothing, so nothing is
    bought twice beside it. One query."""
    slots = {_weekly_slot(purchase) for purchase in booked if purchase.amount}
    if not slots:
        return []
    others = (
        Purchase.objects.filter(
            year__in={purchase.year for purchase in booked},
            delivery_week__in={purchase.delivery_week for purchase in booked},
            share_article__in={purchase.share_article_id for purchase in booked},
            amount__gt=0,
        )
        .exclude(pk__in={purchase.pk for purchase in booked})
        .select_related("share_article", "seller__contact")
        .order_by("share_article__name", "pk")
    )
    return [
        {
            "share_article_name": purchase.share_article.name,
            "seller_name": purchase.seller.contact.name if purchase.seller else None,
        }
        for purchase in others
        if _weekly_slot(purchase) in slots
    ]
