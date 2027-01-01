"""The offer email's list of goods and prices, for deployments whose resellers
have no login (``has_email_records``): they can't open the order form a link
would lead to, so the email itself holds what the offer PDF shows.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable
from decimal import Decimal
from typing import Any, NamedTuple

from django.utils.html import escape, strip_tags
from django.utils.safestring import mark_safe

from apps.shared.display_formats import DisplayFormats
from apps.shared.host_capabilities import has_email_records
from apps.shared.html_sanitizer import sanitize_rich_text
from apps.shared.languages import LanguageChoices
from apps.shared.tenants.models import TenantSettings
from core.tenant_db import connection

from ..constants import get_offer_price_tiers
from ..models import Offer, Reseller
from ..models.choices import VegetableSizeOptions
from ..utils.sort_order import create_share_article_sorter
from .documentation_export_service import DocumentationExportService
from .send_failures import SendFailure

_TEXTS = {
    "de": {
        "article": "Artikel",
        "description": "Beschreibung",
        "amount_per_pu": "Menge pro VPE",
        "pu": "VPE",
        "tier": "ab {tier} VPE",
        "order": "Bestellungen bitte als Antwort auf diese E-Mail.",
    },
    "en": {
        "article": "Article",
        "description": "Description",
        "amount_per_pu": "Amount per PU",
        "pu": "PU",
        "tier": "From {tier} PU",
        "order": "To order, please reply to this email.",
    },
}

_CELL = "padding: 8px; border: 1px solid #ddd;"
_BLOCK_END = re.compile(r"<br\s*/?>|</(?:p|div|li|h[1-6])>", re.IGNORECASE)


class _Line(NamedTuple):
    article: str
    description: str
    amount_per_pu: str
    # One per column of ``_price_columns``, empty where the tier has no price.
    prices: list[str]


def offer_email_obstacle(
    reseller: Reseller, offers: Iterable[Offer], attachments: list[tuple]
) -> SendFailure | None:
    """Why the reseller's offer email can't go out, or None. ``attachments``
    holds their offer PDF; an email never goes out without it."""
    if not reseller.contact.email:
        return SendFailure.NO_EMAIL_ADDRESS
    if not _listed_offers(reseller, offers):
        return SendFailure.NO_OFFER_FOR_RESELLER
    if not attachments:
        return SendFailure.OFFER_PDF_MISSING
    return None


def offer_list_context(
    reseller: Reseller, offers: Iterable[Offer], language: str | None
) -> dict[str, Any]:
    """What ``offer_with_list`` needs beyond the context every offer email
    gets; nothing where resellers order through the link."""
    if has_email_records():
        return {}

    # As ``offer_period`` and the fallback of the templates themselves.
    language = "de" if language == LanguageChoices.DE else "en"
    settings = TenantSettings.get_current_settings(connection.tenant)
    listed = _listed_offers(reseller, offers)
    columns = _price_columns(listed, language)
    lines = _lines(
        listed,
        [field for field, _label in columns],
        language,
        prices_per_pu=bool(settings and settings.offer_prices_are_per_pu),
    )
    labels = [label for _field, label in columns]
    # The office's own rich text goes out to every reseller: a pasted form or
    # image is dropped first.
    instructions = sanitize_rich_text(
        (settings and settings.order_instructions_offer_reseller) or ""
    )
    instructions_text = _html_to_text(instructions)
    if not instructions_text:
        instructions_text = _TEXTS[language]["order"]
        instructions = f"<p>{escape(instructions_text)}</p>"
    return {
        "offer_list_html": _list_html(lines, labels, language),
        "offer_list_text": _list_text(lines, labels),
        "order_instructions_html": mark_safe(instructions),  # noqa: S308 - sanitized above
        "order_instructions_text": instructions_text,
    }


def _price_fields() -> list[tuple[str, int | float]]:
    """``(field, threshold)`` of each tier the tenant uses: the first tier is
    ``price_1``, and so on. One whose threshold is no number is never charged
    (``tier_price``), so it isn't shown either."""
    return [
        (field, tier)
        for field, tier in zip(
            ("price_1", "price_2", "price_3"), get_offer_price_tiers(), strict=False
        )
        if isinstance(tier, (int, float)) and not isinstance(tier, bool)
    ]


def _listed_offers(reseller: Reseller, offers: Iterable[Offer]) -> list[Offer]:
    """The offers the reseller may see, by article name, unit and size:
    finalized, as a draft stays the office's, not made for another reseller,
    and with a price."""
    fields = [field for field, _tier in _price_fields()]
    article_order = create_share_article_sorter()
    return sorted(
        (
            offer
            for offer in offers
            if offer.is_finalized
            and offer.reseller_id in (None, reseller.id)
            and any(getattr(offer, field) for field in fields)
        ),
        key=lambda offer: article_order(
            {
                "share_article_name": offer.share_article.name,
                "unit": offer.unit,
                "size": offer.size,
            }
        ),
    )


def _price_columns(offers: list[Offer], language: str) -> list[tuple[str, str]]:
    """``(field, label)`` of each tier that at least one offer has a price in."""
    return [
        (field, _TEXTS[language]["tier"].format(tier=f"{tier:g}"))
        for field, tier in _price_fields()
        if any(getattr(offer, field) for offer in offers)
    ]


def _lines(
    offers: list[Offer], price_fields: list[str], language: str, *, prices_per_pu: bool
) -> list[_Line]:
    formats = DisplayFormats.current()
    pu = _TEXTS[language]["pu"]

    def price_text(price: Decimal | None, offer: Offer, unit: str) -> str:
        if not price:
            return ""
        if prices_per_pu:
            return f"{formats.format_money(price * offer.amount_per_pu)}/{pu}"
        return f"{formats.format_money(price)}/{unit}"

    lines = []
    for offer in offers:
        unit = DocumentationExportService.unit_label(offer.unit, language)
        article = offer.share_article.name
        if offer.size and offer.size != VegetableSizeOptions.M:
            size = DocumentationExportService.size_label(offer.size, language)
            article = f"{article}, {size}"
        lines.append(
            _Line(
                article=article,
                description=" ".join(filter(None, [offer.sort, offer.description])),
                amount_per_pu=(
                    f"{formats.format_number(offer.amount_per_pu)} {unit}/{pu}"
                ),
                prices=[
                    price_text(getattr(offer, field), offer, unit)
                    for field in price_fields
                ],
            )
        )
    return lines


def _list_html(lines: list[_Line], labels: list[str], language: str) -> str:
    """The list as a table, every cell escaped here, so the template prints it
    as it is."""
    texts = _TEXTS[language]
    header = "".join(
        f'<th style="{_CELL}">{escape(label)}</th>'
        for label in (
            texts["article"],
            texts["description"],
            texts["amount_per_pu"],
            *labels,
        )
    )
    rows = "".join(
        "<tr>"
        + "".join(
            f'<td style="{_CELL}">{escape(cell)}</td>'
            for cell in (
                line.article,
                line.description,
                line.amount_per_pu,
                *line.prices,
            )
        )
        + "</tr>"
        for line in lines
    )
    return mark_safe(  # noqa: S308 - every label and cell is escaped above
        '<table style="border-collapse: collapse; width: 100%; margin-bottom: 16px;">'
        f'<thead><tr style="background: #f5f5f5; text-align: left;">{header}</tr>'
        f"</thead><tbody>{rows}</tbody></table>"
    )


def _list_text(lines: list[_Line], labels: list[str]) -> str:
    """The list for the plain-text part, two lines per offer."""
    entries = []
    for line in lines:
        description = f" ({line.description})" if line.description else ""
        prices = ", ".join(
            f"{label}: {price}"
            for label, price in zip(labels, line.prices, strict=True)
            if price
        )
        entries.append(
            f"- {line.article}{description}, {line.amount_per_pu}\n  {prices}"
        )
    return "\n".join(entries)


def _html_to_text(rich_text: str) -> str:
    """``rich_text`` for the plain-text part, a line per paragraph."""
    text = html.unescape(strip_tags(_BLOCK_END.sub("\n", rich_text)))
    lines = (line.strip() for line in text.replace("\xa0", " ").splitlines())
    return "\n".join(line for line in lines if line)
