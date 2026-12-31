"""Tests for documentation_views.py — OrganicPurchasesView."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from isoweek import Week
from rest_framework import status

from apps.commissioning.models import OrganicCertificate, Purchase
from apps.commissioning.services.purchase_organic import organic_purchase_rows
from apps.commissioning.tests.factories import (
    PurchaseFactory,
    ResellerFactory,
    ShareArticleFactory,
    StorageFactory,
)

URL = reverse("organic_purchases")


def _article(name="Karotten", organic_status="organic"):
    return ShareArticleFactory(
        name=name, organic_status=organic_status, is_purchased=True
    )


def _purchase(article, **kwargs):
    return PurchaseFactory(
        **{"share_article": article, "amount": Decimal("10.00"), **kwargs}
    )


def _certificate(seller, valid_from=(2026, 1), number=None):
    return OrganicCertificate.objects.create(
        reseller=seller,
        valid_from=Week(*valid_from).monday(),
        certificate_number=number,
    )


def _rows(api_client, date_from="2026-04-06", date_to="2026-04-12"):
    """The rows of a range, by default of week 15, the factory's week."""
    resp = api_client.get(URL, {"date_from": date_from, "date_to": date_to})
    assert resp.status_code == status.HTTP_200_OK
    return resp.data


@pytest.mark.django_db
class TestOrganicPurchasesContent:
    def test_the_articles_status_decides_what_is_listed(self, api_client, tenant):
        """The status column on the purchase itself plays no part."""
        _purchase(_article("Karotten", "organic"), organic_status="conventional")
        _purchase(_article("Lauch", "in_conversion"), organic_status="conventional")
        _purchase(_article("Mais", "conventional"), organic_status="organic")

        rows = _rows(api_client)

        assert [(row["share_article_name"], row["organic_status"]) for row in rows] == [
            ("Karotten", "organic"),
            ("Lauch", "in_conversion"),
        ]

    @pytest.mark.parametrize("amount", [None, Decimal("0.00")])
    def test_a_purchase_without_an_amount_is_left_out(self, api_client, tenant, amount):
        _purchase(_article(), amount=amount)

        assert _rows(api_client) == []

    def test_a_row_carries_week_amount_unit_and_size(self, api_client, tenant):
        _purchase(_article(), amount=Decimal("2.25"), unit="L", size="S")

        (row,) = _rows(api_client)

        assert (row["year"], row["delivery_week"]) == (2026, 15)
        assert (row["amount"], row["unit"], row["size"]) == ("2.25", "L", "S")


@pytest.mark.django_db
class TestOrganicPurchasesSummedOverStorages:
    def test_two_storages_make_one_row(self, api_client, tenant):
        article, seller = _article(), ResellerFactory()
        _purchase(article, seller=seller, amount=Decimal("1.10"))
        _purchase(
            article, seller=seller, amount=Decimal("2.20"), storage=StorageFactory()
        )

        rows = _rows(api_client)

        assert [row["amount"] for row in rows] == ["3.30"]

    @pytest.mark.parametrize("difference", [{"unit": "PCS"}, {"size": "L"}])
    def test_another_unit_or_size_stays_a_row_of_its_own(
        self, api_client, tenant, difference
    ):
        article, seller = _article(), ResellerFactory()
        _purchase(article, seller=seller, amount=Decimal("1.10"))
        _purchase(article, seller=seller, amount=Decimal("2.20"), **difference)

        rows = _rows(api_client)

        assert [row["amount"] for row in rows] == ["1.10", "2.20"]

    def test_two_sellers_of_the_same_name_stay_apart(self, api_client, tenant):
        article = _article()
        for amount in ("1.10", "2.20"):
            _purchase(
                article,
                seller=ResellerFactory(contact__company_name="Biohof Huber"),
                amount=Decimal(amount),
            )

        rows = _rows(api_client)

        assert [row["seller_name"] for row in rows] == ["Biohof Huber"] * 2
        assert sorted(row["amount"] for row in rows) == ["1.10", "2.20"]


@pytest.mark.django_db
class TestOrganicPurchasesSeller:
    def test_a_valid_certificate_gives_its_number(self, api_client, tenant):
        seller = ResellerFactory(
            contact__company_name="Biohof Huber", organic_control_number="DE-ÖKO-006"
        )
        _certificate(seller, number="CERT-1")
        _purchase(_article(), seller=seller)

        (row,) = _rows(api_client)

        assert row["seller_name"] == "Biohof Huber"
        assert row["organic_control_number"] == "DE-ÖKO-006"
        assert row["organic_certificate_number"] == "CERT-1"
        assert row["organic_certificate_missing"] is False

    def test_a_certificate_without_a_number_is_not_missing(self, api_client, tenant):
        seller = ResellerFactory()
        _certificate(seller, number=None)
        _purchase(_article(), seller=seller)

        (row,) = _rows(api_client)

        assert row["organic_certificate_number"] is None
        assert row["organic_certificate_missing"] is False

    def test_a_seller_without_a_certificate_is_flagged(self, api_client, tenant):
        seller = ResellerFactory(contact__company_name="Biohof Huber")
        _purchase(_article(), seller=seller)

        (row,) = _rows(api_client)

        assert row["seller_name"] == "Biohof Huber"
        assert row["organic_control_number"] is None
        assert row["organic_certificate_number"] is None
        assert row["organic_certificate_missing"] is True

    def test_a_purchase_without_a_seller_is_flagged(self, api_client, tenant):
        _purchase(_article(), seller=None)

        (row,) = _rows(api_client)

        assert row["seller_name"] is None
        assert row["organic_control_number"] is None
        assert row["organic_certificate_number"] is None
        assert row["organic_certificate_missing"] is True

    def test_each_week_shows_the_certificate_valid_in_it(self, api_client, tenant):
        seller, article = ResellerFactory(), _article()
        _certificate(seller, valid_from=(2026, 1), number="CERT-1")
        _certificate(seller, valid_from=(2026, 12), number="CERT-2")
        for week in (11, 12):
            _purchase(article, seller=seller, delivery_week=week)

        rows = _rows(
            api_client,
            Week(2026, 11).monday().isoformat(),
            Week(2026, 12).sunday().isoformat(),
        )

        assert [
            (row["delivery_week"], row["organic_certificate_number"]) for row in rows
        ] == [(11, "CERT-1"), (12, "CERT-2")]

    @pytest.mark.parametrize(
        ("name_for_member_pages", "expected"),
        [("Obsthof am See", "Obsthof am See"), (None, "Eva Huber")],
    )
    def test_a_seller_without_a_company_is_still_named(
        self, api_client, tenant, name_for_member_pages, expected
    ):
        seller = ResellerFactory(
            contact__company_name=None,
            contact__first_name="Eva",
            contact__last_name="Huber",
            name_for_member_pages=name_for_member_pages,
        )
        _purchase(_article(), seller=seller)

        (row,) = _rows(api_client)

        assert row["seller_name"] == expected


@pytest.mark.django_db
class TestOrganicPurchasesRange:
    def test_a_partly_touched_week_is_listed_whole_and_its_neighbours_are_not(
        self, api_client, tenant
    ):
        article = _article()
        for week in (14, 15, 16):
            _purchase(article, delivery_week=week)

        rows = _rows(api_client, "2026-04-07", "2026-04-08")

        assert [row["delivery_week"] for row in rows] == [15]

    def test_the_turn_of_the_year_follows_the_iso_year(self, api_client, tenant):
        article = _article()
        for year in (2025, 2026):
            _purchase(article, year=year, delivery_week=1)

        rows = _rows(api_client, "2025-12-29", "2026-01-04")

        assert [(row["year"], row["delivery_week"]) for row in rows] == [(2026, 1)]

    def test_an_archived_purchase_is_included(self, api_client, tenant):
        purchase = _purchase(_article(), year=2025, delivery_week=30)
        assert not Purchase.active.filter(pk=purchase.pk).exists()

        rows = _rows(api_client, "2025-07-21", "2025-07-27")

        assert [(row["year"], row["delivery_week"]) for row in rows] == [(2025, 30)]

    def test_a_reversed_range_is_refused(self, api_client, tenant):
        resp = api_client.get(URL, {"date_from": "2026-04-12", "date_to": "2026-04-06"})

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "query.invalid_param"
        assert resp.data["field"] == "date_from"


@pytest.mark.django_db
class TestOrganicPurchasesOrderAndQueries:
    def test_rows_run_by_article_then_seller_then_week(self, api_client, tenant):
        onions, apples = _article("Zwiebeln"), _article("Äpfel")
        first = ResellerFactory(contact__company_name="Ökohof Adler")
        second = ResellerFactory(contact__company_name="Gärtnerei Zander")
        _purchase(apples, seller=first, delivery_week=16)
        _purchase(onions, seller=first)
        _purchase(apples, seller=first)
        _purchase(apples, seller=second, delivery_week=16)

        rows = _rows(api_client, "2026-04-06", "2026-04-19")

        assert [
            (row["share_article_name"], row["seller_name"], row["delivery_week"])
            for row in rows
        ] == [
            ("Äpfel", "Gärtnerei Zander", 16),
            ("Äpfel", "Ökohof Adler", 15),
            ("Äpfel", "Ökohof Adler", 16),
            ("Zwiebeln", "Ökohof Adler", 15),
        ]

    def test_another_unit_does_not_split_a_seller_from_its_weeks(
        self, api_client, tenant
    ):
        article = _article()
        first = ResellerFactory(contact__company_name="Biohof Adler")
        second = ResellerFactory(contact__company_name="Biohof Zander")
        for seller in (second, first):
            for unit in ("PCS", "KG"):
                for week in (16, 15):
                    _purchase(article, seller=seller, unit=unit, delivery_week=week)

        rows = _rows(api_client, "2026-04-06", "2026-04-19")

        assert [
            (row["seller_name"], row["delivery_week"], row["unit"]) for row in rows
        ] == [
            (name, week, unit)
            for name in ("Biohof Adler", "Biohof Zander")
            for week in (15, 16)
            for unit in ("KG", "PCS")
        ]

    def test_two_sellers_of_one_name_each_keep_their_weeks_together(
        self, api_client, tenant
    ):
        article = _article()
        sellers = [
            ResellerFactory(
                contact__company_name="Biohof Huber", organic_control_number=number
            )
            for number in ("DE-ÖKO-001", "DE-ÖKO-006")
        ]
        for week in (15, 16):
            for seller in sellers:
                _purchase(article, seller=seller, delivery_week=week)

        rows = _rows(api_client, "2026-04-06", "2026-04-19")

        numbers = [row["organic_control_number"] for row in rows]
        assert numbers[0] == numbers[1] != numbers[2] == numbers[3]
        assert [row["delivery_week"] for row in rows] == [15, 16, 15, 16]

    def test_more_weeks_and_sellers_add_no_query(self, tenant):
        article = _article()
        for week in range(6, 16):
            seller = ResellerFactory()
            _certificate(seller)
            _purchase(article, seller=seller, delivery_week=week)

        def selects(date_from):
            with CaptureQueriesContext(connection) as queries:
                rows = organic_purchase_rows(date_from, date(2026, 4, 12))
            # django-tenants sets the search path in statements of its own.
            return len(rows), sum(
                query["sql"].startswith("SELECT") for query in queries.captured_queries
            )

        assert selects(Week(2026, 15).monday()) == (1, 2)
        assert selects(Week(2026, 6).monday()) == (10, 2)
