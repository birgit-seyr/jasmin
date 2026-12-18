"""Fill the data lists of an empty test instance, so that a farm can try
forecasts, planning, offers and orders without typing in its articles first.

Creates share articles with prices, extra articles, crates with a deposit,
plots, suppliers and reseller customers (``demo_data.py``). Everything a farm
tries out itself, and what its host application syncs (stations, share types,
sizes), is left alone. The resellers have no email address, so nothing is sent
until the office enters one.

Refuses to run once any of these lists has a row: the demo rows can't be told
apart from a farm's own afterwards.

Usage:
    python manage.py seed_demo_data                                     # inside Tapir
    python manage.py tenant_command seed_demo_data --schema=<schema>    # standalone
"""

from __future__ import annotations

import random
from datetime import date
from decimal import Decimal
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from isoweek import Week

from apps.commissioning.constants import (
    get_default_tax_rate_articles,
    get_default_tax_rate_crates,
)
from apps.commissioning.management.demo_data import (
    ARTICLES,
    CRATES,
    CUSTOMERS,
    EXTRA_ARTICLES,
    PLOTS,
    SUPPLIERS,
    DemoArticle,
    DemoCompany,
)
from apps.commissioning.models import (
    Crate,
    CrateNetPrice,
    Plot,
    Reseller,
    ShareArticle,
    ShareArticleNetPrice,
)
from apps.commissioning.models.choices import (
    ShareOptions,
    UnitOptions,
    VegetableSizeOptions,
)
from apps.commissioning.services.reseller_and_delivery_station_service import (
    ResellerAndDeliveryStationService,
)
from apps.shared.money import round_money

EXTRA_ARTICLE_TAX_RATE = Decimal("19.00")

# How the per-PU and price columns name each unit.
PER_PU_COLUMN: dict[str, str] = {
    UnitOptions.KG: "kg",
    UnitOptions.PCS: "pieces",
    UnitOptions.BUNCH: "bunches",
}
PRICE_COLUMN: dict[str, str] = {
    UnitOptions.KG: "kg",
    UnitOptions.PCS: "pieces",
    UnitOptions.BUNCH: "bunch",
}

GRAM = Decimal("0.001")
# A size's weight, and an order price tier's price, as a share of the medium
# size's weight and of the first tier's price.
SIZE_FACTOR: dict[str, Decimal] = {
    VegetableSizeOptions.S: Decimal("0.7"),
    VegetableSizeOptions.M: Decimal("1"),
    VegetableSizeOptions.L: Decimal("1.4"),
}
TIER_FACTOR: dict[int, Decimal] = {
    1: Decimal("1"),
    2: Decimal("0.95"),
    3: Decimal("0.9"),
}


class Command(BaseCommand):
    help = "Fill the data lists of an empty test instance with demo data."

    def handle(self, *args: Any, **options: Any) -> None:
        for model in (ShareArticle, Crate, Plot, Reseller):
            if model.objects.exists():
                raise CommandError(
                    f"{model.__name__} already has rows. The demo data is only for "
                    "an instance whose data lists are still empty."
                )
        monday = Week.withdate(timezone.localdate()).monday()
        with transaction.atomic():
            crates = _create_crates(monday)
            Plot.objects.bulk_create(Plot(name=name) for name in PLOTS)
            suppliers = {
                company.name: _create_company(company, is_seller=True)
                for company in SUPPLIERS
            }
            for company in CUSTOMERS:
                _create_company(company, is_reseller=True)
            for article_number, article in enumerate(ARTICLES, start=101):
                _create_article(article, article_number, crates, suppliers, monday)
            _create_extra_articles(monday)
        self.stdout.write(
            self.style.SUCCESS(
                f"{len(ARTICLES)} share articles, {len(EXTRA_ARTICLES)} extra "
                f"articles, {len(CRATES)} crates, {len(PLOTS)} plots, "
                f"{len(SUPPLIERS)} suppliers, {len(CUSTOMERS)} resellers"
            )
        )


def _create_crates(monday: date) -> dict[str, Crate]:
    crates = {}
    for demo_crate in CRATES:
        crate = Crate.objects.create(
            name=demo_crate.name, short_name=demo_crate.short_name
        )
        CrateNetPrice.objects.create(
            crate=crate,
            price=demo_crate.deposit,
            tax_rate=get_default_tax_rate_crates(),
            valid_from=monday,
        )
        crates[crate.name] = crate
    return crates


def _create_company(
    company: DemoCompany, *, is_seller: bool = False, is_reseller: bool = False
) -> Reseller:
    return ResellerAndDeliveryStationService().create_reseller(
        {
            "company_name": company.name,
            "address": company.address,
            "zip_code": company.zip_code,
            "city": company.city,
            "country": "Deutschland",
            "name_for_member_pages": company.name,
            "is_seller": is_seller,
            "is_reseller": is_reseller,
            "invoice_via_email": False,
        }
    )


def _per_pu_columns(
    article: DemoArticle, per_pu: Decimal, use: str
) -> dict[str, Decimal]:
    """A crate's amount in the article's unit and, where the weight is known,
    in kg or pieces too."""
    columns = {f"default_{PER_PU_COLUMN[article.unit]}_per_pu_{use}": per_pu}
    if article.weight is None:
        return columns
    weight = Decimal(article.weight)
    if article.unit == UnitOptions.KG:
        pieces = max(round(per_pu / weight), 1)
        columns[f"default_pieces_per_pu_{use}"] = Decimal(pieces)
    else:
        columns[f"default_kg_per_pu_{use}"] = per_pu * weight
    return columns


def _size_columns(article: DemoArticle) -> dict[str, Decimal]:
    """The weights and counts of the small, medium and large size."""
    if article.weight is None:
        return {}
    columns: dict[str, Decimal] = {}
    for size, factor in SIZE_FACTOR.items():
        weight = (Decimal(article.weight) * factor).quantize(GRAM)
        if article.unit == UnitOptions.BUNCH:
            columns[f"kg_per_bunch_{size}"] = weight
            if article.pieces_per_bunch is not None:
                columns[f"pieces_per_bunch_{size}"] = Decimal(article.pieces_per_bunch)
            continue
        columns[f"kg_per_piece_{size}"] = weight
        # The article list edits whole pieces per kg, and the column ends
        # below 100.
        pieces = round(1 / weight)
        if 2 <= pieces < 100:
            columns[f"pieces_per_kg_{size}"] = Decimal(pieces)
    return columns


def _description(article: DemoArticle) -> str:
    if article.weight is None:
        return "lose"
    weight = Decimal(article.weight)
    amount = (
        f"{weight} kg".replace(".", ",") if weight >= 1 else f"{int(weight * 1000)} g"
    )
    if article.unit == UnitOptions.BUNCH:
        return f"ca. {amount} pro Bund"
    text = f"ca. {amount} pro Stück"
    return f"lose, {text}" if article.unit == UnitOptions.KG else text


def _create_article(
    article: DemoArticle,
    article_number: int,
    crates: dict[str, Crate],
    suppliers: dict[str, Reseller],
    monday: date,
) -> None:
    is_purchased = article.supplier is not None
    per_pu = Decimal(article.per_pu)
    # Potatoes and other goods by the heavy crate go into a share less finely.
    is_heavy = article.unit == UnitOptions.KG and per_pu >= 8
    # Seeded, so that every farm gets the same values.
    pick = random.Random(f"{article.name} {article.unit}").choice  # noqa: S311
    share_article = ShareArticle.objects.create(
        article_number=str(article_number),
        name=article.name,
        description=_description(article),
        share_option=ShareOptions.HARVEST_SHARE,
        is_purchased=is_purchased,
        is_sold_to_resellers=True,
        for_markets=True,
        organic_status=ShareArticle.OrganicStatus.ORGANIC,
        default_movement_unit=article.unit,
        default_offer_unit=article.unit,
        default_harvesting_unit=article.unit,
        default_packing_boxes_unit=article.unit,
        default_commissioning_unit=article.unit,
        default_market_unit=article.unit,
        default_crate_harvest=crates[article.crate],
        default_crate_reseller=crates[article.reseller_crate or article.crate],
        # A farm with two or more stations sees both of these; one at a third
        # would be missing from the packing lists of a farm that has only two.
        default_packing_station=pick((1, 2)),
        percentage_added_to_bulk_packing_list=pick((3, 5, 10)),
        percentage_added_to_commissioning_list_packing=pick((3, 5, 10)),
        packing_step_kg=Decimal("0.1") if is_heavy else Decimal("0.05"),
        packing_step_pieces=Decimal("1"),
        packing_step_bunches=Decimal("1"),
        seller_1=suppliers[article.supplier] if article.supplier else None,
        **_size_columns(article),
        **_per_pu_columns(article, per_pu, "purchase" if is_purchased else "harvest"),
        **_per_pu_columns(
            article, Decimal(article.reseller_per_pu or article.per_pu), "reseller"
        ),
    )
    price = Decimal(article.price)
    price_column = PRICE_COLUMN[article.unit]
    ShareArticleNetPrice.objects.create(
        share_article=share_article,
        tax_rate=get_default_tax_rate_articles(),
        valid_from=monday,
        **{
            f"net_price_for_boxes_{price_column}": price,
            **{
                f"net_price_for_orders_{price_column}_{tier}": round_money(
                    price * factor
                )
                for tier, factor in TIER_FACTOR.items()
            },
        },
    )


def _create_extra_articles(monday: date) -> None:
    for article_number, (name, price) in enumerate(EXTRA_ARTICLES, start=901):
        extra = ShareArticle.objects.create(
            article_number=str(article_number),
            name=name,
            is_extra=True,
            is_sold_to_resellers=True,
            default_movement_unit=UnitOptions.PCS,
            default_offer_unit=UnitOptions.PCS,
        )
        ShareArticleNetPrice.objects.create(
            share_article=extra,
            tax_rate=EXTRA_ARTICLE_TAX_RATE,
            net_price_for_orders_pieces_1=price,
            valid_from=monday,
        )
