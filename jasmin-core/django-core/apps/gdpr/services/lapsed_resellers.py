"""Resellers past their retention, for the retention sweep."""

from __future__ import annotations

import datetime

from django.db.models import Exists, OuterRef, Q, QuerySet

from apps.commissioning.models import (
    AdditionalTheoreticalPurchase,
    DeliveryNoteReseller,
    InvoiceReseller,
    Order,
    Purchase,
    Reseller,
    TheoreticalPurchase,
)
from apps.shared.retention import RESELLER_RETENTION_YEARS, end_of_year_cutoff

from .subjects import ACTIVE_SUPPLIER, anonymized_reseller_q


def reseller_retention_cutoff() -> datetime.date:
    """The latest day a reseller's last activity may fall on and be past the
    retention period, which runs from the end of that day's calendar year."""
    return end_of_year_cutoff(RESELLER_RETENTION_YEARS)


def resellers_past_retention(cutoff: datetime.date) -> QuerySet[Reseller]:
    """Resellers not yet anonymised whose orders, delivery notes and invoices,
    and the farm's purchases from them, all lie on or before ``cutoff``: the
    newest of them is the last activity.

    A reseller with none of the four has no last activity and stays. So does
    one that still supplies the farm: an active seller or supplier, or one the
    farm bought from, or planned to, after the cutoff's year. One with purchases
    alone stays too while it is an active customer or donation recipient, who
    may be about to order. An order and a purchase count by their year, a
    document without a date as recent.
    """
    orders = Order.objects.filter(reseller=OuterRef("pk"))
    notes = DeliveryNoteReseller.objects.filter(order__reseller=OuterRef("pk"))
    invoices = InvoiceReseller.objects.filter(reseller=OuterRef("pk"))
    purchases = Purchase.objects.filter(seller=OuterRef("pk"))
    # The purchase row of a plan can sit with another supplier.
    planned = TheoreticalPurchase.objects.filter(seller=OuterRef("pk"))
    planned_on_top = AdditionalTheoreticalPurchase.objects.filter(seller=OuterRef("pk"))
    recent = Q(date__isnull=True) | Q(date__gt=cutoff)
    active_customer = Q(is_reseller=True, is_active_reseller=True) | Q(
        is_donation_recipient=True, is_active_donation_recipient=True
    )
    supplied_only = Q(Exists(purchases)) & ~active_customer
    still_supplying = (
        ACTIVE_SUPPLIER
        | Exists(purchases.filter(year__gt=cutoff.year))
        | Exists(planned.filter(year__gt=cutoff.year))
        | Exists(planned_on_top.filter(year__gt=cutoff.year))
    )
    return (
        Reseller.objects.filter(
            Exists(orders) | Exists(notes) | Exists(invoices) | supplied_only
        )
        .exclude(Exists(orders.filter(year__gt=cutoff.year)))
        .exclude(Exists(notes.filter(recent)))
        .exclude(Exists(invoices.filter(recent)))
        .exclude(still_supplying)
        .exclude(anonymized_reseller_q())
        .select_related("linked_user", "contact")
        .order_by("pk")
    )
