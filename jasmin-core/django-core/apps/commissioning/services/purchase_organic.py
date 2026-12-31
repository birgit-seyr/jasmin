"""The organic status of a purchase.

A purchase carries its share article's organic status. ``organic`` and
``in_conversion`` can only be carried through from a seller holding an
organic certificate valid on the Monday of the purchase's delivery week; a
purchase without one is still saved, and is flagged so the office sees the
missing certificate.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from datetime import date
from typing import Any

from isoweek import Week

from apps.shared.iso_week_filters import iso_week_window_for_dates

from ..models import OrganicCertificate, Purchase, ShareArticle
from ..utils.sort_order import alphabetical_key, create_share_article_sorter

CERTIFIED_STATUSES = (
    ShareArticle.OrganicStatus.ORGANIC,
    ShareArticle.OrganicStatus.IN_CONVERSION,
)


def add_organic_status(
    model: str, rows: list[dict[str, Any]], groups: Iterable[Mapping[str, Any]]
) -> None:
    """Fill in each purchase summary row's ``organic_status`` and
    ``organic_certificate_missing`` from the purchases in the summary's
    ``groups``; the summary of another ``model`` is left as it is."""
    if model != "purchase":
        return
    purchases = [entry for group in groups for entry in group["actual_entries"]]
    missing = purchases_missing_a_certificate(purchases)
    by_id = {purchase.pk: purchase for purchase in purchases}
    for row in rows:
        purchase = by_id[row["id"]]
        row["organic_status"] = purchase.share_article.organic_status
        row["organic_certificate_missing"] = purchase.pk in missing


def certificates_on_delivery(
    purchases: Collection[Purchase],
) -> dict[str, OrganicCertificate]:
    """The organic certificate each purchase's seller holds on the Monday of
    the delivery week, by the purchase's id; a purchase without one is left
    out. One query, however many weeks the purchases span."""
    seller_ids = {purchase.seller_id for purchase in purchases if purchase.seller_id}
    by_seller: dict[str, list[OrganicCertificate]] = {}
    for certificate in OrganicCertificate.objects.filter(reseller_id__in=seller_ids):
        by_seller.setdefault(certificate.reseller_id, []).append(certificate)

    held: dict[str, OrganicCertificate] = {}
    for purchase in purchases:
        if not purchase.seller_id:
            continue
        monday = Week(purchase.year, purchase.delivery_week).monday()
        for certificate in by_seller.get(purchase.seller_id, []):
            if certificate.is_active_at(monday):
                held[purchase.pk] = certificate
    return held


def purchases_missing_a_certificate(purchases: Iterable[Purchase]) -> set[str]:
    """The ids of the purchases of an organic or in-conversion article whose
    seller holds no organic certificate valid in their delivery week, a
    purchase without a seller included."""
    claiming = [
        purchase
        for purchase in purchases
        if purchase.share_article.organic_status in CERTIFIED_STATUSES
    ]
    certified = certificates_on_delivery(claiming)
    return {purchase.pk for purchase in claiming if purchase.pk not in certified}


def organic_purchase_rows(date_from: date, date_to: date) -> list[dict[str, Any]]:
    """The documented purchases of organic and in-conversion articles in every
    ISO week the dates touch, archived ones included, summed over the storages
    per week, article, unit, size and seller. They run by article, then seller,
    then week, each with the certificate valid in its week."""
    purchases = list(
        Purchase.objects.filter(
            iso_week_window_for_dates(date_from, date_to),
            share_article__organic_status__in=CERTIFIED_STATUSES,
            amount__gt=0,
        ).select_related("share_article", "seller__contact")
    )
    certificates = certificates_on_delivery(purchases)
    rows: dict[tuple[Any, ...], dict[str, Any]] = {}
    for purchase in purchases:
        key = (
            purchase.year,
            purchase.delivery_week,
            purchase.share_article_id,
            purchase.unit,
            purchase.size,
            purchase.seller_id,
        )
        if key in rows:
            rows[key]["amount"] += purchase.amount
            continue
        seller = purchase.seller
        certificate = certificates.get(purchase.pk)
        rows[key] = {
            "year": purchase.year,
            "delivery_week": purchase.delivery_week,
            "share_article_name": purchase.share_article.name,
            "organic_status": purchase.share_article.organic_status,
            "amount": purchase.amount,
            "unit": purchase.unit,
            "size": purchase.size,
            # The order the frontend names a seller in (``sellerLabel``).
            "seller_name": (
                seller.contact.company_name
                or seller.name_for_member_pages
                or str(seller)
                if seller
                else None
            ),
            "organic_control_number": seller.organic_control_number if seller else None,
            "organic_certificate_number": (
                certificate.certificate_number if certificate else None
            ),
            "organic_certificate_missing": certificate is None,
        }
    article_order = create_share_article_sorter()

    def inspection_order(
        entry: tuple[tuple[Any, ...], dict[str, Any]],
    ) -> tuple[Any, ...]:
        (*_, seller_id), row = entry
        article, unit, size = article_order(row)
        # The id keeps two sellers of one name apart.
        seller = (alphabetical_key(row["seller_name"] or ""), seller_id or "")
        return (article, seller, row["year"], row["delivery_week"], unit, size)

    return [row for _, row in sorted(rows.items(), key=inspection_order)]
