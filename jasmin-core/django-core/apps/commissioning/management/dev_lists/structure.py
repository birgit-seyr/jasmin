"""The farm set-up the seeded weeks rest on: the tenant's own where it has one,
otherwise a small one of the seed's."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from django.contrib.auth import get_user_model
from django.core.management.base import CommandError

from apps.commissioning.models import (
    ContactEntity,
    Crate,
    DeliveryStation,
    DeliveryStationDay,
    OrdersDeliveryDay,
    Plot,
    Reseller,
    ShareArticle,
    SharesDeliveryDay,
    ShareType,
    ShareTypeVariation,
    ShareTypeVariationGrossPrice,
    Storage,
)
from apps.commissioning.models.choices import (
    DayNumberOptions,
    DeliveryCycleOptions,
    ShareOptions,
    ShareTypeVariationSizeOptions,
    UnitOptions,
)

from .catalogue import CUSTOMERS, HARVEST_CRATE, LEAF_CRATE, PRODUCE, SUPPLIERS, Company

ADMIN_PERSONA_EMAIL = "test-admin@example.com"
TAX_RATE_FOOD = Decimal("7.00")
SIZE_ORDER = list(ShareTypeVariationSizeOptions.values)

# The amount-per-PU columns of an article, per unit: harvest, reseller, purchase.
_PU_FIELDS: dict[str, tuple[str, str, str]] = {
    UnitOptions.KG: (
        "default_kg_per_pu_harvest",
        "default_kg_per_pu_reseller",
        "default_kg_per_pu_purchase",
    ),
    UnitOptions.PCS: (
        "default_pieces_per_pu_harvest",
        "default_pieces_per_pu_reseller",
        "default_pieces_per_pu_purchase",
    ),
    UnitOptions.BUNCH: (
        "default_bunches_per_pu_harvest",
        "default_bunches_per_pu_reseller",
        "default_bunches_per_pu_purchase",
    ),
}


@dataclass(frozen=True)
class ShareTypeSpec:
    name: str
    short_name: str
    share_option: str
    sizes: tuple[tuple[str, Decimal], ...]
    is_packed_bulk: bool
    is_additional: bool


HARVEST_SHARE_TYPE = ShareTypeSpec(
    "Ernteanteil",
    "Ernte",
    ShareOptions.HARVEST_SHARE,
    (("S", Decimal("18.00")), ("M", Decimal("24.00"))),
    is_packed_bulk=False,
    is_additional=False,
)
FRUIT_SHARE_TYPE = ShareTypeSpec(
    "Obstanteil",
    "Obst",
    ShareOptions.HARVEST_SHARE_FRUITS_ONLY,
    (("ONE_SIZE", Decimal("7.00")),),
    is_packed_bulk=True,
    is_additional=False,
)
HONEY_SHARE_TYPE = ShareTypeSpec(
    "Honiganteil",
    "Honig",
    ShareOptions.HONEY_SHARE,
    (("ONE_SIZE", Decimal("6.50")),),
    is_packed_bulk=True,
    is_additional=True,
)


@dataclass
class FarmSetup:
    """What the seeded weeks plan, subscribe and order with."""

    admin: Any
    harvest_type: ShareType
    fruit_type: ShareType
    honey_type: ShareType
    bread_type: ShareType | None
    station_days: list[DeliveryStationDay]
    large_station_day: DeliveryStationDay
    articles: dict[str, ShareArticle]
    plots: list[Plot]
    customers: list[Reseller]


def build_farm_setup(monday: date) -> FarmSetup:
    """The tenant's set-up in the week of ``monday``, with what the seed needs
    and it lacks added; a row the seed creates is valid from ``monday`` on."""
    admin = get_user_model().objects.filter(email=ADMIN_PERSONA_EMAIL).first()
    if admin is None:
        raise CommandError(
            f"No user {ADMIN_PERSONA_EMAIL}; seed_test_users runs first."
        )
    _ensure_storages()
    station_days = _station_days(monday)
    suppliers = {
        company.name: _company(company, is_supplier=True) for company in SUPPLIERS
    }
    return FarmSetup(
        admin=admin,
        harvest_type=_share_type(HARVEST_SHARE_TYPE, monday),
        fruit_type=_share_type(FRUIT_SHARE_TYPE, monday),
        honey_type=_share_type(HONEY_SHARE_TYPE, monday),
        bread_type=_open_share_type(ShareOptions.BREAD_SHARE, monday),
        station_days=station_days,
        large_station_day=_large_station_day(station_days),
        articles=_articles(_crates(), suppliers),
        plots=_plots(),
        customers=[_company(company, is_supplier=False) for company in CUSTOMERS],
    )


def last_delivery_day(station_days: list[DeliveryStationDay]) -> SharesDeliveryDay:
    """The week's last delivery day with stations: the one the resellers order
    for and every seeded article is planned on."""
    return max(
        (station_day.delivery_day for station_day in station_days),
        key=lambda day: day.day_number,
    )


def _ensure_storages() -> None:
    if not Storage.objects.filter(is_short_term_harvest_storage=True).exists():
        Storage.objects.create(name="Kühlraum", is_short_term_harvest_storage=True)
    if not Storage.objects.filter(is_long_term_harvest_storage=True).exists():
        Storage.objects.create(name="Lager", is_long_term_harvest_storage=True)


def _open_share_type(share_option: str, on: date) -> ShareType | None:
    return (
        ShareType.current.active_at_date(on).filter(share_option=share_option).first()
    )


def _share_type(spec: ShareTypeSpec, monday: date) -> ShareType:
    """The open share type of ``spec``'s option, or a new one with its sizes."""
    share_type = _open_share_type(spec.share_option, monday)
    if share_type is not None:
        return share_type
    share_type = ShareType.objects.create(
        name=spec.name,
        short_name=spec.short_name,
        share_option=spec.share_option,
        delivery_cycle=DeliveryCycleOptions.WEEKLY,
        needs_complex_planning=spec.share_option == ShareOptions.HARVEST_SHARE,
        is_additional_share_type=spec.is_additional,
        valid_from=monday,
    )
    for size, price in spec.sizes:
        variation = ShareTypeVariation.objects.create(
            share_type=share_type,
            size=size,
            capacity=100,
            is_packed_bulk=spec.is_packed_bulk,
            valid_from=monday,
        )
        ShareTypeVariationGrossPrice.objects.create(
            share_type_variation=variation,
            valid_from=monday,
            price_per_delivery=price,
            tax_rate=TAX_RATE_FOOD,
        )
    return share_type


def _station_days(monday: date) -> list[DeliveryStationDay]:
    """The station days of the delivery days running in ``monday``'s week; a
    Friday with one farm-shop station where there are none. The day the
    resellers order for gets its order-day defaults."""
    days = SharesDeliveryDay.current.active_at_date(monday)
    station_days = list(
        DeliveryStationDay.current.active_at_date(monday)
        .filter(delivery_day__in=days, delivery_station__is_active=True)
        .select_related("delivery_station", "delivery_day")
        .order_by("delivery_day__day_number", "tour_number", "stop_order")
    )
    if not station_days:
        station_days = [_farm_shop_station_day(monday)]
    day = last_delivery_day(station_days)
    OrdersDeliveryDay.objects.get_or_create(
        day_number=day.day_number,
        defaults={
            "default_harvesting_day": day.default_harvesting_day,
            "default_washing_day": day.default_washing_day,
            "default_cleaning_day": day.default_cleaning_day,
            "default_packing_day": day.default_packing_day,
        },
    )
    return station_days


def _farm_shop_station_day(monday: date) -> DeliveryStationDay:
    friday, _ = SharesDeliveryDay.objects.get_or_create(
        day_number=DayNumberOptions.FRIDAY,
        valid_until=None,
        defaults={
            "valid_from": monday,
            "default_harvesting_day": DayNumberOptions.WEDNESDAY,
            "default_washing_day": DayNumberOptions.THURSDAY,
            "default_cleaning_day": DayNumberOptions.THURSDAY,
            "default_packing_day": DayNumberOptions.THURSDAY,
        },
    )
    station, _ = DeliveryStation.objects.get_or_create(short_name="Hofladen am Feld")
    station_day, _ = DeliveryStationDay.objects.get_or_create(
        delivery_station=station,
        delivery_day=friday,
        defaults={"valid_from": monday, "capacity": 100, "tour_number": 1},
    )
    return station_day


def _large_station_day(station_days: list[DeliveryStationDay]) -> DeliveryStationDay:
    """The station of the last delivery day with room for the most members: the
    seeded members pick up there, so its sheet runs onto a second page."""
    day = last_delivery_day(station_days)
    return max(
        (
            station_day
            for station_day in station_days
            if station_day.delivery_day_id == day.pk
        ),
        key=lambda station_day: station_day.capacity,
    )


def _company(company: Company, *, is_supplier: bool) -> Reseller:
    reseller = Reseller.objects.filter(contact__company_name=company.name).first()
    if reseller is not None:
        return reseller
    contact = ContactEntity.objects.create(
        company_name=company.name,
        address=company.address,
        zip_code=company.zip_code,
        city=company.city,
        country="Deutschland",
    )
    return Reseller.objects.create(
        contact=contact,
        name_for_member_pages=company.name,
        is_seller=is_supplier,
        is_reseller=not is_supplier,
        invoice_name=company.name,
        invoice_address=company.address,
        invoice_plz=company.zip_code,
        invoice_city=company.city,
    )


def _crates() -> dict[str, Crate]:
    crates = {}
    for name, short_name in ((HARVEST_CRATE, "E60"), (LEAF_CRATE, "SF")):
        crate = Crate.objects.filter(name=name).first()
        crates[name] = crate or Crate.objects.create(name=name, short_name=short_name)
    return crates


def _plots() -> list[Plot]:
    """The active plots by name; three of the seed's where the farm has fewer."""
    plots = list(Plot.objects.filter(is_active=True).order_by("name"))
    taken = {plot.name.lower() for plot in plots}
    for name in ("Acker Nord", "Acker Süd", "Folientunnel"):
        if len(plots) >= 3:
            break
        if name.lower() not in taken:
            plots.append(Plot.objects.create(name=name))
    return plots


def _articles(
    crates: dict[str, Crate], suppliers: dict[str, Reseller]
) -> dict[str, ShareArticle]:
    """The share article of every seeded produce, by name: the existing one
    as it is, else a new one."""
    existing: dict[str, ShareArticle] = {}
    for found in ShareArticle.objects.filter(
        name__in=[produce.name for produce in PRODUCE]
    ).order_by("pk"):
        existing.setdefault(found.name, found)
    articles = {}
    for produce in PRODUCE:
        article = existing.get(produce.name)
        if article is None:
            harvest, reseller, purchase = _PU_FIELDS[produce.unit]
            article = ShareArticle.objects.create(
                name=produce.name,
                share_option=produce.share_option,
                is_purchased=produce.is_purchased,
                is_sold_to_resellers=True,
                for_markets=True,
                organic_status=ShareArticle.OrganicStatus.ORGANIC,
                default_movement_unit=produce.unit,
                default_offer_unit=produce.unit,
                default_harvesting_unit=produce.unit,
                default_packing_boxes_unit=produce.unit,
                default_commissioning_unit=produce.unit,
                default_market_unit=produce.unit,
                default_crate_harvest=crates[produce.crate],
                default_crate_reseller=crates[produce.crate],
                seller_1=suppliers.get(produce.supplier or ""),
                **{harvest: produce.per_pu, reseller: produce.per_pu},
                **({purchase: produce.per_pu} if produce.is_purchased else {}),
            )
        articles[produce.name] = article
    return articles
