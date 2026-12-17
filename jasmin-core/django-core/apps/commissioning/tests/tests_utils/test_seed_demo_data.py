"""``seed_demo_data`` fills the empty data lists of a test instance, and only
those."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from io import StringIO

import pytest
import time_machine
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from apps.commissioning.management.demo_data import (
    ARTICLES,
    CRATES,
    CUSTOMERS,
    EXTRA_ARTICLES,
    PLOTS,
    SUPPLIERS,
)
from apps.commissioning.models import (
    Crate,
    DeliveryStation,
    Forecast,
    Offer,
    OfferGroup,
    Order,
    Plot,
    Reseller,
    ShareArticle,
    ShareContent,
    ShareType,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _wednesday():
    with time_machine.travel(datetime(2031, 3, 5, 12, 0), tick=False):
        yield


@pytest.fixture
def empty_lists(tenant):
    """The lists the command fills, without rows other tests committed; the
    test's rollback brings those back."""
    tables = ", ".join(
        connection.ops.quote_name(model._meta.db_table)
        for model in (ShareArticle, Crate, Plot, Reseller)
    )
    with connection.cursor() as cursor:
        cursor.execute(f"TRUNCATE {tables} CASCADE")


def _seed() -> None:
    call_command("seed_demo_data", stdout=StringIO())


def test_fills_the_data_lists(empty_lists):
    _seed()

    assert ShareArticle.objects.filter(is_extra=False).count() == len(ARTICLES)
    assert ShareArticle.objects.filter(is_extra=True).count() == len(EXTRA_ARTICLES)
    assert Crate.objects.count() == len(CRATES)
    assert Plot.objects.count() == len(PLOTS)
    assert Reseller.objects.filter(is_seller=True).count() == len(SUPPLIERS)
    assert Reseller.objects.filter(is_reseller=True).count() == len(CUSTOMERS)


def test_leaves_what_the_farm_tries_out_and_what_its_host_syncs(empty_lists):
    models = (
        DeliveryStation,
        ShareType,
        Forecast,
        ShareContent,
        Offer,
        Order,
        OfferGroup,
    )
    before = {model: model.objects.count() for model in models}

    _seed()

    assert {model: model.objects.count() for model in models} == before


def test_a_harvested_article_has_its_packaging_weight_and_price(empty_lists):
    _seed()

    article = ShareArticle.objects.get(name="Fenchel", default_movement_unit="PCS")
    price = article.pricing.get()

    assert article.is_purchased is False
    assert article.seller_1 is None
    assert article.description == "ca. 200 g pro Stück"
    assert article.default_pieces_per_pu_harvest == Decimal("30")
    assert article.default_kg_per_pu_harvest == Decimal("6")
    assert article.default_pieces_per_pu_purchase is None
    assert article.kg_per_piece_S == Decimal("0.14")
    assert article.kg_per_piece_M == Decimal("0.2")
    assert article.kg_per_piece_L == Decimal("0.28")
    assert article.pieces_per_kg_M == Decimal("5")
    assert price.net_price_for_orders_pieces_1 == Decimal("0.90")
    assert price.net_price_for_orders_pieces_3 == Decimal("0.81")
    assert price.valid_from == date(2031, 3, 3)


def test_a_bought_in_article_has_its_supplier(empty_lists):
    _seed()

    article = ShareArticle.objects.get(name="Möhren Zukauf")

    assert article.is_purchased is True
    assert article.seller_1.contact.company_name == "Naturkost Großhandel Süd"
    assert article.default_kg_per_pu_purchase == Decimal("400")
    assert article.default_kg_per_pu_harvest is None
    assert article.default_kg_per_pu_reseller == Decimal("10")
    assert article.default_crate_reseller.name == "Napfkisten 3,5er"


def test_every_bought_in_article_is_named_as_the_app_names_it(empty_lists):
    _seed()

    for article in ShareArticle.objects.filter(is_extra=False):
        assert article.name.endswith(" Zukauf") is article.is_purchased


def test_a_bunch_has_its_weight_and_pieces(empty_lists):
    _seed()

    article = ShareArticle.objects.get(name="Möhren Bund")

    assert article.kg_per_bunch_M == Decimal("0.8")
    assert article.pieces_per_bunch_M == Decimal("8")
    assert article.default_bunches_per_pu_harvest == 10
    assert article.default_kg_per_pu_harvest == Decimal("8")
    assert article.kg_per_piece_M is None


def test_articles_are_packed_at_stations_every_farm_with_two_has(empty_lists):
    _seed()

    stations = ShareArticle.objects.filter(is_extra=False).values_list(
        "default_packing_station", flat=True
    )

    assert set(stations) == {1, 2}


def test_the_resellers_get_offers_but_no_email(empty_lists):
    _seed()

    default_group = OfferGroup.get_default()
    assert default_group is not None
    for reseller in Reseller.objects.filter(is_reseller=True):
        assert reseller.offer_group == default_group
        assert reseller.invoice_name == reseller.contact.company_name
        assert reseller.contact.email is None
        assert reseller.invoice_email is None
        assert reseller.invoice_via_email is False


def test_refuses_lists_that_already_have_rows(empty_lists):
    Plot.objects.create(name="Eigener Acker")

    with pytest.raises(CommandError, match="Plot already has rows"):
        _seed()

    assert not ShareArticle.objects.exists()
