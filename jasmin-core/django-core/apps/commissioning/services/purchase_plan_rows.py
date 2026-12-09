"""Which purchase summary row shows a slot's plan.

A weekly slot (article, unit, size and storage) can hold purchases from several
suppliers, one row each. Each planned amount, a ``TheoreticalPurchase`` or an
``AdditionalTheoreticalPurchase``, shows on its own supplier's row, or where
that supplier has none, on the slot's documented purchase, the row the planner
leaves the plan on (``_ensure_purchase_placeholder``). Every other row shows
no plan, so the purchase list asks for each planned amount once. A plan without
a supplier, as an order's is, shows on the slot's row without one, if any.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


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
