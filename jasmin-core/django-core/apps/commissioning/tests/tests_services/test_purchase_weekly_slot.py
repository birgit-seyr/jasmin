"""A purchase's weekly slot, where the office's purchases, the planner's
placeholders and the bulk "set as expected" meet.

A purchase always sits on ``PURCHASE_DAY``, whatever day a client sends, and a
new one fills the empty placeholder of its supplier and storage instead of
adding a second row. The
planner's placeholder never takes over a purchase documented from another
supplier, nor joins one as an empty row, and "set as expected" writes the
selected supplier's row only. The summary shows each planned amount on one row
of the slot.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest import mock

import pytest
import time_machine
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status

from apps.commissioning.constants import PURCHASE_DAY
from apps.commissioning.models import (
    AdditionalTheoreticalPurchase,
    MovementShareArticle,
    Purchase,
)
from apps.commissioning.services.documentation_summary_service import (
    DocumentationSummaryService,
)
from apps.commissioning.services.purchase_plan_rows import (
    bought_elsewhere,
    row_amount_per_pu,
)
from apps.commissioning.services.theoretical_objects import (
    TheoreticalSourceData,
    _ensure_purchase_placeholder,
)
from apps.commissioning.tests.factories import (
    AdditionalTheoreticalPurchaseFactory,
    PurchaseFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareContentFactory,
    StorageFactory,
    TheoreticalPurchaseFactory,
)

YEAR, WEEK = 2026, 15
PURCHASE_URL = reverse("purchase-list")
BULK_URL = reverse("purchase-bulk-set-as-expected")


@pytest.fixture(autouse=True)
def _frozen_clock():
    # Week 15 of 2026 is the current week on its Monday, so the documentation
    # endpoints accept writes to it.
    with time_machine.travel(datetime.datetime(2026, 4, 6, 12, 0), tick=False):
        yield


@pytest.fixture
def storage():
    return StorageFactory(is_short_term_harvest_storage=True)


@pytest.fixture
def article():
    return ShareArticleFactory(is_purchased=True)


def _row(article, storage, seller, amount):
    return PurchaseFactory(
        year=YEAR,
        delivery_week=WEEK,
        day_number=PURCHASE_DAY,
        share_article=article,
        unit="KG",
        size="M",
        storage=storage,
        seller=seller,
        amount=amount,
    )


def _plan(article, storage, seller):
    return TheoreticalSourceData(
        year=YEAR,
        delivery_week=WEEK,
        delivery_day=2,
        harvesting_day=None,
        washing_day=None,
        cleaning_day=None,
        share_article=article,
        amount=Decimal("8"),
        unit="KG",
        size="M",
        note=None,
        washing=False,
        cleaning=False,
        forecast=None,
        is_purchased=True,
        share_content=ShareContentFactory(share_article=article),
        seller=seller,
        storage=storage,
    )


def _slot(article):
    return Purchase.objects.filter(share_article=article)


@pytest.mark.django_db
class TestPlannerPlaceholder:
    def test_a_purchase_from_another_supplier_keeps_its_supplier_and_the_plan(
        self, tenant, article, storage
    ):
        """No empty row joins it: "set as expected" on one would book the plan
        on top of the purchase."""
        other, planned = ResellerFactory(), ResellerFactory()
        documented = _row(article, storage, other, Decimal("5"))

        _ensure_purchase_placeholder(_plan(article, storage, planned))

        documented.refresh_from_db()
        assert documented.seller_id == other.pk
        assert _slot(article).count() == 1

    def test_beside_a_purchase_from_another_supplier_the_placeholder_follows(
        self, tenant, article, storage
    ):
        other, planned = ResellerFactory(), ResellerFactory()
        documented = _row(article, storage, other, Decimal("5"))
        placeholder = _row(article, storage, ResellerFactory(), None)

        plan = _plan(article, storage, planned)
        # Twice: a second plan run finds the slot's rows as the first left them.
        _ensure_purchase_placeholder(plan)
        _ensure_purchase_placeholder(plan)

        documented.refresh_from_db()
        placeholder.refresh_from_db()
        assert documented.seller_id == other.pk
        assert placeholder.seller_id == planned.pk
        assert _slot(article).count() == 2

    def test_the_planned_suppliers_purchase_is_the_slots_row(
        self, tenant, article, storage
    ):
        planned = ResellerFactory()
        _row(article, storage, planned, Decimal("5"))

        _ensure_purchase_placeholder(_plan(article, storage, planned))

        assert _slot(article).count() == 1

    def test_an_empty_placeholder_follows_the_plan_to_its_supplier(
        self, tenant, article, storage
    ):
        placeholder = _row(article, storage, ResellerFactory(), None)
        planned = ResellerFactory()

        _ensure_purchase_placeholder(_plan(article, storage, planned))

        placeholder.refresh_from_db()
        assert placeholder.seller_id == planned.pk
        assert _slot(article).count() == 1

    def test_a_plan_without_a_supplier_keeps_the_placeholders(
        self, tenant, article, storage
    ):
        seller = ResellerFactory()
        placeholder = _row(article, storage, seller, None)

        _ensure_purchase_placeholder(_plan(article, storage, None))

        placeholder.refresh_from_db()
        assert placeholder.seller_id == seller.pk
        assert _slot(article).count() == 1

    @pytest.mark.parametrize(
        ("unit", "amount_per_pu"),
        [
            ("KG", Decimal("12.5")),
            ("PCS", Decimal("80")),
            ("BUNCH", Decimal("20")),
            ("L", None),
        ],
    )
    def test_a_new_placeholder_starts_from_the_articles_amount_per_pu(
        self, tenant, storage, unit, amount_per_pu
    ):
        article = ShareArticleFactory(
            is_purchased=True,
            default_kg_per_pu_purchase=Decimal("12.5"),
            default_pieces_per_pu_purchase=Decimal("80"),
            default_bunches_per_pu_purchase=20,
            default_kg_per_pu_harvest=Decimal("5"),
        )
        plan = _plan(article, storage, ResellerFactory())
        plan.unit = unit

        _ensure_purchase_placeholder(plan)

        placeholder = _slot(article).get()
        assert (placeholder.amount, placeholder.amount_per_pu) == (None, amount_per_pu)

    def test_an_article_without_an_amount_per_pu_leaves_it_empty(
        self, tenant, article, storage
    ):
        _ensure_purchase_placeholder(_plan(article, storage, ResellerFactory()))

        assert _slot(article).get().amount_per_pu is None

    @pytest.mark.parametrize("another_supplier", [False, True])
    def test_a_later_plan_keeps_the_offices_amount_per_pu(
        self, tenant, storage, another_supplier
    ):
        article = ShareArticleFactory(
            is_purchased=True, default_kg_per_pu_purchase=Decimal("15")
        )
        seller = ResellerFactory()
        placeholder = _row(article, storage, seller, None)
        Purchase.objects.filter(pk=placeholder.pk).update(amount_per_pu=Decimal("10"))
        planned = ResellerFactory() if another_supplier else seller

        _ensure_purchase_placeholder(_plan(article, storage, planned))

        row = _slot(article).get()
        assert (row.pk, row.seller_id) == (placeholder.pk, planned.pk)
        assert row.amount_per_pu == Decimal("10")


@pytest.mark.django_db
class TestOfficePurchase:
    def _post(self, api_client, article, storage, seller, **extra):
        """What the purchase page sends: a week, a seller, no weekday."""
        return api_client.post(
            PURCHASE_URL,
            {
                "year": YEAR,
                "delivery_week": WEEK,
                "share_article": str(article.id),
                "unit": "KG",
                "size": "M",
                "amount": "4",
                "storage": str(storage.id),
                **({"seller": str(seller.id)} if seller else {}),
                **extra,
            },
            format="json",
        )

    def test_a_day_the_client_sends_gives_way_to_the_weekly_slot(
        self, api_client, tenant, article, storage
    ):
        resp = self._post(
            api_client, article, storage, ResellerFactory(), day_number=PURCHASE_DAY + 2
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert Purchase.objects.get(id=resp.data["id"]).day_number == PURCHASE_DAY

    @pytest.mark.parametrize("day_number", [None, PURCHASE_DAY + 2])
    def test_an_edit_keeps_the_purchase_on_its_weekly_slot(
        self, api_client, tenant, article, storage, day_number
    ):
        purchase = _row(article, storage, ResellerFactory(), Decimal("5"))

        resp = api_client.patch(
            reverse("purchase-detail", args=[purchase.pk]),
            {"day_number": day_number, "amount": "6"},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK, resp.data
        purchase.refresh_from_db()
        assert (purchase.day_number, purchase.amount) == (PURCHASE_DAY, Decimal("6"))

    def test_without_a_supplier_fills_the_placeholder_without_one(
        self, api_client, tenant, article, storage
    ):
        placeholder = _row(article, storage, None, None)

        resp = self._post(api_client, article, storage, None)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert resp.data["id"] == placeholder.id
        placeholder.refresh_from_db()
        assert placeholder.amount == Decimal("4")
        assert _slot(article).count() == 1

    def test_fills_the_empty_placeholder_of_its_supplier_and_storage(
        self, api_client, user, tenant, article, storage
    ):
        seller = ResellerFactory()
        placeholder = _row(article, storage, seller, None)

        resp = self._post(api_client, article, storage, seller)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert resp.data["id"] == placeholder.id
        placeholder.refresh_from_db()
        assert placeholder.amount == Decimal("4")
        assert placeholder.created_by_id == user.pk
        assert _slot(article).count() == 1
        assert MovementShareArticle.objects.filter(purchase=placeholder).exists()

    def test_next_to_another_suppliers_placeholder_gets_its_own_row(
        self, api_client, tenant, article, storage
    ):
        placeholder = _row(article, storage, ResellerFactory(), None)
        seller = ResellerFactory()

        resp = self._post(api_client, article, storage, seller)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        purchase = Purchase.objects.get(id=resp.data["id"])
        assert (purchase.day_number, purchase.seller_id) == (PURCHASE_DAY, seller.pk)
        placeholder.refresh_from_db()
        assert placeholder.amount is None
        assert _slot(article).count() == 2

    def test_a_placeholder_in_another_storage_is_left_alone(
        self, api_client, tenant, article, storage
    ):
        seller = ResellerFactory()
        placeholder = _row(article, StorageFactory(), seller, None)

        resp = self._post(api_client, article, storage, seller)

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert resp.data["id"] != placeholder.id
        placeholder.refresh_from_db()
        assert placeholder.amount is None


@pytest.mark.django_db
class TestSetAsExpected:
    def _item(self, article, storage, **extra):
        return {
            "id": str(article.id),
            "year": YEAR,
            "delivery_week": WEEK,
            "theoretical_purchase_amount": "8",
            "theoretical_purchase_unit": "KG",
            "theoretical_purchase_size": "M",
            "storage": str(storage.id),
            **extra,
        }

    def test_writes_the_selected_suppliers_row_only(
        self, api_client, tenant, article, storage
    ):
        planned, other = ResellerFactory(), ResellerFactory()
        placeholder = _row(article, storage, planned, None)
        bought = _row(article, storage, other, Decimal("0"))

        resp = api_client.post(
            BULK_URL,
            {"selectedData": [self._item(article, storage, seller=str(planned.id))]},
            format="json",
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT, resp.data
        placeholder.refresh_from_db()
        bought.refresh_from_db()
        assert placeholder.amount == Decimal("8")
        assert bought.amount == Decimal("0")
        assert _slot(article).count() == 2

    def test_a_row_without_a_supplier_is_written_as_one(
        self, api_client, tenant, article, storage
    ):
        placeholder = _row(article, storage, None, None)
        bought = _row(article, storage, ResellerFactory(), Decimal("0"))

        resp = api_client.post(
            BULK_URL,
            {"selectedData": [self._item(article, storage, seller=None)]},
            format="json",
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT, resp.data
        placeholder.refresh_from_db()
        bought.refresh_from_db()
        assert placeholder.amount == Decimal("8")
        assert bought.amount == Decimal("0")

    def test_a_client_that_sends_no_seller_writes_the_slots_empty_row(
        self, api_client, tenant, article, storage
    ):
        placeholder = _row(article, storage, ResellerFactory(), None)
        bought = _row(article, storage, ResellerFactory(), Decimal("0"))

        resp = api_client.post(
            BULK_URL, {"selectedData": [self._item(article, storage)]}, format="json"
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT, resp.data
        placeholder.refresh_from_db()
        bought.refresh_from_db()
        assert placeholder.amount == Decimal("8")
        assert bought.amount == Decimal("0")
        assert _slot(article).count() == 2

    def test_an_unknown_seller_is_refused(self, api_client, tenant, article, storage):
        placeholder = _row(article, storage, ResellerFactory(), None)

        resp = api_client.post(
            BULK_URL,
            {"selectedData": [self._item(article, storage, seller="unknown")]},
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        placeholder.refresh_from_db()
        assert placeholder.amount is None

    @pytest.mark.usefixtures("tenant")
    @pytest.mark.parametrize("seller_sent", ["its own", "null", "none"])
    @pytest.mark.parametrize("stored", [Decimal("5"), Decimal("8")])
    def test_a_purchase_entered_meanwhile_keeps_its_amount(
        self, api_client, article, storage, seller_sent, stored
    ):
        """Another amount than the expected one is refused, the same one is not."""
        seller = None if seller_sent == "null" else ResellerFactory()
        bought = _row(article, storage, seller, stored)
        sent = {} if seller_sent == "none" else {"seller": seller and str(seller.id)}

        resp = api_client.post(
            BULK_URL,
            {"selectedData": [self._item(article, storage, **sent)]},
            format="json",
        )

        if stored == Decimal("8"):
            assert resp.status_code == status.HTTP_204_NO_CONTENT, resp.data
        else:
            assert resp.status_code == status.HTTP_409_CONFLICT, resp.data
            assert resp.data["code"] == "documentation.amount_differs"
            assert resp.data["details"] == {"article": article.name}
        bought.refresh_from_db()
        assert bought.amount == stored
        assert _slot(article).count() == 1

    @pytest.mark.usefixtures("tenant")
    @pytest.mark.parametrize("with_supplier", [True, False])
    def test_a_purchase_from_elsewhere_is_named_and_both_stay_booked(
        self, api_client, article, storage, with_supplier
    ):
        planned = ResellerFactory()
        other = ResellerFactory() if with_supplier else None
        placeholder = _row(article, storage, planned, None)
        bought = _row(article, storage, other, Decimal("5"))

        resp = api_client.post(
            BULK_URL,
            {"selectedData": [self._item(article, storage, seller=str(planned.id))]},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert resp.data == {
            "bought_elsewhere": [
                {
                    "share_article_name": article.name,
                    "seller_name": other.contact.name if other else None,
                }
            ]
        }
        placeholder.refresh_from_db()
        bought.refresh_from_db()
        assert (placeholder.amount, bought.amount) == (Decimal("8"), Decimal("5"))

    def test_a_row_booked_as_nothing_names_no_purchase_from_elsewhere(
        self, api_client, tenant, article, storage
    ):
        """The stock covers the row's plan, so nothing is bought twice."""
        planned = ResellerFactory()
        placeholder = _row(article, storage, planned, None)
        _row(article, storage, ResellerFactory(), Decimal("5"))
        item = self._item(
            article, storage, seller=str(planned.id), theoretical_purchase_amount="0.00"
        )

        resp = api_client.post(BULK_URL, {"selectedData": [item]}, format="json")

        assert resp.status_code == status.HTTP_204_NO_CONTENT, resp.data
        placeholder.refresh_from_db()
        assert placeholder.amount == Decimal("0")

    def test_rows_booked_together_are_not_named(
        self, api_client, tenant, article, storage
    ):
        sellers = [ResellerFactory(), ResellerFactory()]
        for seller in sellers:
            _row(article, storage, seller, None)

        resp = api_client.post(
            BULK_URL,
            {
                "selectedData": [
                    self._item(article, storage, seller=str(seller.id))
                    for seller in sellers
                ]
            },
            format="json",
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT, resp.data
        assert _slot(article).filter(amount=Decimal("8")).count() == 2

    @pytest.mark.usefixtures("tenant")
    @pytest.mark.parametrize(
        "difference", [{"delivery_week": WEEK + 1}, {"unit": "PCS"}, {"size": "L"}]
    )
    def test_a_purchase_of_another_week_unit_or_size_is_not_named(
        self, api_client, article, storage, difference
    ):
        planned = ResellerFactory()
        _row(article, storage, planned, None)
        bought = _row(article, storage, ResellerFactory(), Decimal("5"))
        Purchase.objects.filter(pk=bought.pk).update(**difference)

        resp = api_client.post(
            BULK_URL,
            {"selectedData": [self._item(article, storage, seller=str(planned.id))]},
            format="json",
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT, resp.data

    def test_naming_the_purchases_from_elsewhere_costs_one_query(self, tenant, storage):
        booked = []
        for _ in range(3):
            article = ShareArticleFactory(is_purchased=True)
            booked.append(_row(article, storage, ResellerFactory(), Decimal("8")))
            _row(article, storage, ResellerFactory(), Decimal("5"))

        with CaptureQueriesContext(connection) as queries:
            others = bought_elsewhere(booked)

        assert len(others) == 3
        # django-tenants adds a ``SET search_path``; only the lookup counts.
        selects = [q for q in queries if q["sql"].startswith("SELECT")]
        assert len(selects) == 1


def _planned(article, storage, seller, amount, note=""):
    return TheoreticalPurchaseFactory(
        year=YEAR,
        delivery_week=WEEK,
        day_number=PURCHASE_DAY,
        share_article=article,
        storage=storage,
        seller=seller,
        amount=Decimal(amount),
        note=note,
    )


def _rows(article, **scope):
    """The week's purchase rows of ``article``, whatever other tests left."""
    rows = DocumentationSummaryService.get_summary(YEAR, WEEK, "purchase", **scope)
    return [row for row in rows if row["share_article"] == article.id]


def _summary(article, **scope):
    return {
        row["id"]: (
            row["theoretical_purchase_amount"],
            row["additional_theoretical_purchase_amount"],
        )
        for row in _rows(article, **scope)
    }


@pytest.mark.django_db
class TestThePlanShowsOnce:
    def test_on_its_own_suppliers_row_and_on_no_other(self, tenant, article, storage):
        planned, other = ResellerFactory(), ResellerFactory()
        placeholder = _row(article, storage, planned, None)
        bought = _row(article, storage, other, Decimal("5"))
        _planned(article, storage, planned, "8")
        AdditionalTheoreticalPurchaseFactory(
            year=YEAR,
            delivery_week=WEEK,
            day_number=PURCHASE_DAY,
            share_article=article,
            storage=storage,
            seller=other,
            amount=Decimal("2"),
        )

        assert _summary(article) == {
            placeholder.id: (Decimal("8"), 0),
            bought.id: (0, Decimal("2")),
        }

    def test_without_its_suppliers_row_on_the_documented_purchase(
        self, tenant, article, storage
    ):
        other = ResellerFactory()
        empty = _row(article, storage, ResellerFactory(), None)
        bought = _row(article, storage, other, Decimal("5"))
        _planned(article, storage, ResellerFactory(), "8", note="Bio")

        rows = {row["id"]: row for row in _rows(article)}

        assert rows[bought.id]["theoretical_purchase_amount"] == Decimal("8")
        assert rows[bought.id]["note"] == "Bio"
        assert rows[empty.id]["theoretical_purchase_amount"] == 0
        assert rows[empty.id]["theoretical_id"] is None

    def test_without_a_supplier_on_the_row_without_one(self, tenant, article, storage):
        bought = _row(article, storage, ResellerFactory(), Decimal("5"))
        loose = _row(article, storage, None, None)
        _planned(article, storage, None, "6")

        assert _summary(article) == {bought.id: (0, 0), loose.id: (Decimal("6"), 0)}

    def test_without_a_supplier_or_a_row_without_one_on_the_documented_purchase(
        self, tenant, article, storage
    ):
        empty = _row(article, storage, ResellerFactory(), None)
        bought = _row(article, storage, ResellerFactory(), Decimal("5"))
        _planned(article, storage, None, "6")

        assert _summary(article) == {empty.id: (0, 0), bought.id: (Decimal("6"), 0)}

    def test_the_rows_of_a_slot_come_documented_first_then_by_id(
        self, tenant, article, storage
    ):
        """The purchase list shares a line's stock out in this order, so it
        must not follow the order the database happens to return."""
        empty_rows = sorted(
            (_row(article, storage, ResellerFactory(), None) for _ in range(2)),
            key=lambda row: row.pk,
        )
        bought = _row(article, storage, ResellerFactory(), Decimal("5"))

        assert [row["id"] for row in _rows(article)] == [
            bought.id,
            *(row.id for row in empty_rows),
        ]

    def test_the_slots_note_shows_on_every_row(self, tenant, article, storage):
        planned = ResellerFactory()
        placeholder = _row(article, storage, planned, None)
        bought = _row(article, storage, ResellerFactory(), Decimal("5"))
        _planned(article, storage, planned, "8", note="Bio")

        rows = _rows(article)

        assert {row["id"]: row["note"] for row in rows} == {
            placeholder.id: "Bio",
            bought.id: "Bio",
        }

    def test_a_supplier_sees_the_plan_the_whole_slot_gives_its_row(
        self, tenant, article, storage
    ):
        """Filtered to the planned supplier, whose plan sits on another
        supplier's purchase, the list has no row for it."""
        planned, other = ResellerFactory(), ResellerFactory()
        bought = _row(article, storage, other, Decimal("5"))
        _planned(article, storage, planned, "8")

        assert _summary(article, seller=other.id) == {bought.id: (Decimal("8"), 0)}
        assert _summary(article, seller=planned.id) == {}

    def test_a_saved_row_echoes_the_plan_it_shows_in_the_list(
        self, tenant, article, storage
    ):
        planned, other = ResellerFactory(), ResellerFactory()
        placeholder = _row(article, storage, planned, None)
        bought = _row(article, storage, other, Decimal("5"))
        _planned(article, storage, planned, "8")

        assert _summary(article, single_id=bought.id, seller=other.id) == {
            bought.id: (0, 0)
        }
        assert _summary(article, single_id=placeholder.id) == {
            placeholder.id: (Decimal("8"), 0)
        }


@pytest.mark.django_db
class TestAmountPerPuInTheSummary:
    @pytest.fixture
    def oranges(self):
        return ShareArticleFactory(
            is_purchased=True, default_kg_per_pu_purchase=Decimal("15")
        )

    @pytest.mark.parametrize("stored", [None, Decimal("0")])
    def test_a_row_without_one_shows_the_articles(
        self, tenant, oranges, storage, stored
    ):
        """An order already typed keeps its amount: it is stored in the
        article's unit, and the row is only read."""
        seller = ResellerFactory()
        row = _row(oranges, storage, seller, None)
        Purchase.objects.filter(pk=row.pk).update(amount_per_pu=stored)
        typed = AdditionalTheoreticalPurchaseFactory(
            year=YEAR,
            delivery_week=WEEK,
            day_number=PURCHASE_DAY,
            share_article=oranges,
            storage=storage,
            seller=seller,
            amount=Decimal("30"),
        )

        [shown] = _rows(oranges)

        assert shown["amount_per_pu"] == Decimal("15")
        assert shown["additional_theoretical_purchase_amount"] == Decimal("30")
        row.refresh_from_db()
        typed.refresh_from_db()
        assert (row.amount_per_pu, typed.amount) == (stored, Decimal("30"))

    def test_the_offices_own_wins_over_the_articles(self, tenant, oranges, storage):
        row = _row(oranges, storage, ResellerFactory(), None)
        Purchase.objects.filter(pk=row.pk).update(amount_per_pu=Decimal("10"))

        assert [shown["amount_per_pu"] for shown in _rows(oranges)] == [Decimal("10")]

    def test_stays_empty_where_the_article_has_none_either(
        self, tenant, article, storage
    ):
        _row(article, storage, ResellerFactory(), None)

        assert [shown["amount_per_pu"] for shown in _rows(article)] == [None]

    def test_reading_the_articles_costs_no_query(
        self, tenant, oranges, storage, django_assert_num_queries
    ):
        for _ in range(3):
            _row(oranges, storage, ResellerFactory(), None)
        _, _, actual = DocumentationSummaryService._fetch_entry_querysets(
            DocumentationSummaryService._get_managers("purchase"),
            DocumentationSummaryService._build_base_filter(YEAR, WEEK),
            model="purchase",
        )
        rows = list(actual.filter(share_article=oranges.pk))

        with django_assert_num_queries(0):
            shown = [row_amount_per_pu("purchase", row) for row in rows]

        assert shown == [Decimal("15")] * 3


@pytest.mark.django_db
class TestAdditionalAmountOnTheSlot:
    def test_a_documented_purchase_takes_it_and_keeps_its_fields(
        self, tenant, article, storage
    ):
        seller = ResellerFactory()
        documented = _row(article, storage, seller, Decimal("5"))
        Purchase.objects.filter(pk=documented.pk).update(amount_per_pu=Decimal("2.5"))

        with mock.patch.object(
            DocumentationSummaryService, "_get_short_term_storage", return_value=storage
        ):
            instance = DocumentationSummaryService.add_additional_theoretical_amount(
                {
                    "share_article": article.id,
                    "year": YEAR,
                    "delivery_week": WEEK,
                    "unit": "KG",
                    "size": "M",
                    "seller": seller.id,
                    "amount": 3,
                },
                "purchase",
            )

        assert instance.pk == documented.pk
        documented.refresh_from_db()
        assert (documented.amount, documented.amount_per_pu) == (
            Decimal("5"),
            Decimal("2.5"),
        )
        assert AdditionalTheoreticalPurchase.objects.filter(
            share_article=article, seller=seller, amount=Decimal("3")
        ).exists()
        assert _slot(article).count() == 1

    def test_without_a_supplier_a_second_amount_replaces_the_first(
        self, tenant, article, storage
    ):
        with mock.patch.object(
            DocumentationSummaryService, "_get_short_term_storage", return_value=storage
        ):
            for amount in (3, 5):
                DocumentationSummaryService.add_additional_theoretical_amount(
                    {
                        "share_article": article.id,
                        "year": YEAR,
                        "delivery_week": WEEK,
                        "unit": "KG",
                        "size": "M",
                        "amount": amount,
                    },
                    "purchase",
                )

        additional = AdditionalTheoreticalPurchase.objects.get(share_article=article)
        assert (additional.seller_id, additional.amount) == (None, Decimal("5"))
        planned = MovementShareArticle.objects.filter(
            share_article=article, movement_type="PURCHASE", is_theoretical=True
        )
        assert [movement.amount for movement in planned] == [Decimal("5")]
