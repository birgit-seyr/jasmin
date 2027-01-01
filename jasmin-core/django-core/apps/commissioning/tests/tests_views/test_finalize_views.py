"""Tests for finalize_views.py — BulkFinalize/Unfinalize views."""

from __future__ import annotations

import datetime
import importlib
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
import time_machine
from django.apps import apps as django_apps
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.commissioning.models import CrateOrderContent, ShareContent
from apps.commissioning.tests.factories import (
    CrateFactory,
    DeliveryNoteContentFactory,
    ForecastFactory,
    HarvestFactory,
    JasminUserFactory,
    OfferFactory,
    OrderContentFactory,
    OrderFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareFactory,
    ShareTypeVariationFactory,
)
from apps.commissioning.views.finalize_views import _get_finalization_status

URL_FINALIZE = reverse("bulk_finalize")
URL_UNFINALIZE = reverse("bulk_unfinalize")
URL_FINALIZE_SC = reverse("bulk_finalize_share_content")
URL_UNFINALIZE_SC = reverse("bulk_unfinalize_share_content")


def _finalizable_invoice(tenant):
    """An InvoiceReseller with one item, not yet finalized — ready for the
    bulk endpoint to finalize. Mirrors the setup in test_invoice_service."""
    from apps.commissioning.models import DeliveryNoteReseller
    from apps.commissioning.services import InvoiceService

    user = JasminUserFactory()
    reseller = ResellerFactory()
    order = OrderFactory(reseller=reseller)
    delivery_note = DeliveryNoteReseller.objects.create(order=order, date=date.today())
    DeliveryNoteContentFactory(
        delivery_note=delivery_note,
        share_article=ShareArticleFactory(),
        amount=Decimal("10.000"),
        unit="KG",
        size="M",
        price_per_unit=Decimal("2.50"),
    )
    delivery_note.finalize(user=user)
    return InvoiceService.create_from_delivery_note(delivery_note)


def _order_line(tenant):
    return OrderContentFactory()


def _delivery_note_line(tenant):
    return DeliveryNoteContentFactory()


def _invoice_line(tenant):
    return _finalizable_invoice(tenant).items.get()


def _crate_line(**parent):
    return CrateOrderContent.objects.create(
        crate_type=CrateFactory(),
        amount=Decimal("3"),
        price_per_unit=Decimal("1.50"),
        tax_rate=Decimal("19.00"),
        **parent,
    )


def _crate_line_of_an_order(tenant):
    return _crate_line(order=OrderFactory())


def _crate_line_of_an_order_line(tenant):
    return _crate_line(order_content=OrderContentFactory())


# ---------------------------------------------------------------------------
# BulkFinalizeView
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestBulkFinalizeView:
    def test_finalizes_orders(self, api_client, tenant):
        o1 = OrderFactory()
        o2 = OrderFactory()

        resp = api_client.post(
            URL_FINALIZE,
            {"model": "Order", "ids": [str(o1.id), str(o2.id)]},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["finalized_count"] == 2

    def test_already_finalized(self, api_client, tenant):
        o = OrderFactory()
        # Finalize via queryset to avoid FinalizedProtectedMixin issues
        type(o).objects.filter(pk=o.pk).update(is_finalized=True)
        o.refresh_from_db()

        resp = api_client.post(
            URL_FINALIZE,
            {"model": "Order", "ids": [str(o.id)]},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["already_finalized_count"] == 1

    def test_missing_model_returns_400(self, api_client, tenant):
        resp = api_client.post(
            URL_FINALIZE,
            {"ids": ["some-id"]},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_missing_ids_returns_400(self, api_client, tenant):
        resp = api_client.post(
            URL_FINALIZE,
            {"model": "Order"},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_empty_ids_returns_400(self, api_client, tenant):
        resp = api_client.post(
            URL_FINALIZE,
            {"model": "Order", "ids": []},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_nonexistent_ids_returns_404(self, api_client, tenant):
        resp = api_client.post(
            URL_FINALIZE,
            {"model": "Order", "ids": ["00000000-0000-0000-0000-000000000000"]},
            format="json",
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_invalid_model_returns_400(self, api_client, tenant):
        resp = api_client.post(
            URL_FINALIZE,
            {"model": "NonExistentModel", "ids": ["x"]},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_mixed_batch_one_empty_invoice_does_not_roll_back_the_valid_one(
        self, api_client, tenant
    ):
        """A single bad item (an empty, item-less invoice raising a
        commissioning ``JasminError``) must NOT abort the whole batch: the
        valid invoice still finalizes and the empty one is reported in
        ``errors[]``. A domain error escaping the per-item loop would propagate
        out of the view's ``@transaction.atomic`` and roll back every
        already-finalized item, breaking the partial-success contract. A
        partial failure surfaces as HTTP 207."""
        from apps.commissioning.models import InvoiceReseller

        valid = _finalizable_invoice(tenant)
        empty = InvoiceReseller.objects.create(
            reseller=ResellerFactory(), date=date.today()
        )

        resp = api_client.post(
            URL_FINALIZE,
            {
                "model": "InvoiceReseller",
                "ids": [str(valid.id), str(empty.id)],
            },
            format="json",
        )

        # Partial success → 207 Multi-Status (not 200), so a client branching
        # on the status line sees the failure instead of skipping errors[].
        assert resp.status_code == status.HTTP_207_MULTI_STATUS
        assert resp.data["finalized_count"] == 1
        assert len(resp.data["errors"]) == 1
        assert resp.data["errors"][0]["id"] == str(empty.id)

        # Non-vacuity / the actual regression guard: the valid invoice really
        # persisted as finalized (the empty one's failure did not roll back the
        # outer atomic block), and the empty one stayed unfinalized.
        valid.refresh_from_db()
        assert valid.is_finalized is True
        empty.refresh_from_db()
        assert empty.is_finalized is False

    def test_an_invoice_without_a_price_is_reported_and_stays_a_draft(
        self, api_client, tenant
    ):
        priced = _finalizable_invoice(tenant)
        unpriced = _finalizable_invoice(tenant)
        unpriced.items.update(price_per_unit=None)
        article = unpriced.items.get().share_article

        resp = api_client.post(
            URL_FINALIZE,
            {
                "model": "InvoiceReseller",
                "ids": [str(priced.id), str(unpriced.id)],
            },
            format="json",
        )

        assert resp.status_code == status.HTTP_207_MULTI_STATUS, resp.data
        assert resp.data["finalized_count"] == 1
        [error] = resp.data["errors"]
        assert error["id"] == str(unpriced.id)
        assert error["code"] == "invoice.price_missing"
        assert article.name in error["error"]
        assert error["details"] == {"context": "named", "articles": article.name}
        priced.refresh_from_db()
        unpriced.refresh_from_db()
        assert priced.is_finalized is True
        assert unpriced.is_finalized is False

    def test_all_succeed_returns_200_with_no_errors(self, api_client, tenant):
        """The lower boundary of the 207 contract: a fully-successful batch
        stays HTTP 200 with an empty errors[]."""
        o1 = OrderFactory()
        o2 = OrderFactory()

        resp = api_client.post(
            URL_FINALIZE,
            {"model": "Order", "ids": [str(o1.id), str(o2.id)]},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["finalized_count"] == 2
        assert resp.data["errors"] == []

    def _finalize_lines(self, api_client, model, *lines):
        return api_client.post(
            URL_FINALIZE,
            {"model": model, "ids": [str(line.id) for line in lines]},
            format="json",
        )

    @pytest.mark.parametrize(
        ("model", "draft_line"),
        [
            ("OrderContent", _order_line),
            ("DeliveryNoteContent", _delivery_note_line),
            ("InvoiceResellerContent", _invoice_line),
            ("CrateOrderContent", _crate_line_of_an_order),
            ("CrateOrderContent", _crate_line_of_an_order_line),
        ],
    )
    def test_a_line_of_a_draft_document_is_refused(
        self, api_client, tenant, model, draft_line
    ):
        """A line is finalized with its order, delivery note or invoice, never
        alone: finalized on a draft, it could be neither changed nor deleted."""
        line = draft_line(tenant)

        resp = self._finalize_lines(api_client, model, line)

        assert resp.status_code == status.HTTP_207_MULTI_STATUS, resp.data
        assert resp.data["finalized_count"] == 0
        assert resp.data["already_finalized_count"] == 0
        assert resp.data["errors"] == [
            {
                "id": str(line.id),
                "error": "A line is finalized with its order, delivery note or invoice.",
                "code": "finalize.line_of_draft",
            }
        ]
        line.refresh_from_db()
        assert line.is_finalized is False

    def test_the_documents_of_many_lines_are_read_in_one_query(
        self, api_client, tenant
    ):
        lines = [DeliveryNoteContentFactory() for _ in range(4)]
        note_table = type(lines[0].delivery_note)._meta.db_table

        with CaptureQueriesContext(connection) as ctx:
            resp = self._finalize_lines(api_client, "DeliveryNoteContent", *lines)

        assert resp.status_code == status.HTTP_207_MULTI_STATUS, resp.data
        assert len(resp.data["errors"]) == 4
        note_reads = [
            query["sql"]
            for query in ctx.captured_queries
            if query["sql"].startswith("SELECT")
            and f'FROM "{note_table}"' in query["sql"]
        ]
        assert len(note_reads) == 1

    def test_a_draft_line_of_a_finalized_document_is_finalized(
        self, api_client, tenant
    ):
        line = DeliveryNoteContentFactory()
        notes = type(line.delivery_note).objects
        notes.filter(pk=line.delivery_note_id).update(is_finalized=True)

        resp = self._finalize_lines(api_client, "DeliveryNoteContent", line)

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert resp.data["finalized_count"] == 1
        assert resp.data["errors"] == []
        line.refresh_from_db()
        assert line.is_finalized is True

    def test_a_finalized_line_counts_as_already_finalized(self, api_client, tenant):
        """A line finalized on a draft document is counted, not refused."""
        line = DeliveryNoteContentFactory()
        type(line).objects.filter(pk=line.pk).update(is_finalized=True)

        resp = self._finalize_lines(api_client, "DeliveryNoteContent", line)

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert resp.data["already_finalized_count"] == 1
        assert resp.data["errors"] == []

    def test_a_refused_line_does_not_stop_the_rest_of_the_batch(
        self, api_client, tenant
    ):
        of_a_draft = DeliveryNoteContentFactory()
        of_a_final_note = DeliveryNoteContentFactory()
        notes = type(of_a_final_note.delivery_note).objects
        notes.filter(pk=of_a_final_note.delivery_note_id).update(is_finalized=True)

        resp = self._finalize_lines(
            api_client, "DeliveryNoteContent", of_a_draft, of_a_final_note
        )

        assert resp.status_code == status.HTTP_207_MULTI_STATUS, resp.data
        assert resp.data["finalized_count"] == 1
        assert [error["id"] for error in resp.data["errors"]] == [str(of_a_draft.id)]


# ---------------------------------------------------------------------------
# BulkFinalizeView — offers need a price
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestBulkFinalizeOffersWithoutPrice:
    """An order that reaches no higher tier is charged the first tier's price,
    so an offer without one stays a draft."""

    def _finalize(self, client, *offers):
        return client.post(
            URL_FINALIZE,
            {"model": "offer", "ids": [str(offer.id) for offer in offers]},
            format="json",
        )

    def test_only_the_offer_without_a_price_is_refused(self, api_client, tenant):
        priced = OfferFactory(price_1=Decimal("2.00"))
        unpriced = OfferFactory()

        resp = self._finalize(api_client, priced, unpriced)

        assert resp.status_code == status.HTTP_207_MULTI_STATUS
        assert resp.data["finalized_count"] == 1
        assert [(e["id"], e["code"]) for e in resp.data["errors"]] == [
            (str(unpriced.id), "offer.price_missing")
        ]
        priced.refresh_from_db()
        assert priced.is_finalized is True
        unpriced.refresh_from_db()
        assert unpriced.is_finalized is False

    @pytest.mark.parametrize(
        "prices",
        [
            {"price_1": Decimal("0.00")},
            {"price_2": Decimal("1.80"), "price_3": Decimal("1.60")},
        ],
    )
    def test_neither_zero_nor_a_higher_tier_replaces_the_first_price(
        self, api_client, tenant, prices
    ):
        offer = OfferFactory(**prices)

        resp = self._finalize(api_client, offer)

        assert resp.data["errors"][0]["code"] == "offer.price_missing"
        offer.refresh_from_db()
        assert offer.is_finalized is False

    def test_an_already_finalized_offer_without_a_price_is_no_error(
        self, api_client, tenant
    ):
        offer = OfferFactory(is_finalized=True)

        resp = self._finalize(api_client, offer)

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["already_finalized_count"] == 1


# ---------------------------------------------------------------------------
# BulkUnfinalizeView
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestBulkUnfinalizeView:
    def test_unfinalizes_orders(self, api_client, tenant):
        """Orders are immutable once finalized (GoBD); the unfinalize endpoint
        must reject the request rather than silently revert numbering.

        ``FinalizedError`` is a ``ConflictError`` -> HTTP 409."""
        o = OrderFactory()
        type(o).objects.filter(pk=o.pk).update(is_finalized=True)
        o.refresh_from_db()

        resp = api_client.post(
            URL_UNFINALIZE,
            {"model": "Order", "ids": [str(o.id)]},
            format="json",
        )
        assert resp.status_code == status.HTTP_409_CONFLICT

    def test_refuses_to_unfinalize_content_lines(self, api_client, tenant):
        """Line-item content is one-way too: its amount/price/tax feeds the
        parent document's sealed hash, so a finalized content row must not be
        unfinalizable — otherwise it could be edited and re-finalized under a
        still-"immutable" parent. ``FinalizedError`` -> HTTP 409."""
        content = DeliveryNoteContentFactory()
        type(content).objects.filter(pk=content.pk).update(is_finalized=True)

        resp = api_client.post(
            URL_UNFINALIZE,
            {"model": "DeliveryNoteContent", "ids": [str(content.id)]},
            format="json",
        )
        assert resp.status_code == status.HTTP_409_CONFLICT

    def test_404_if_none_are_finalized(self, api_client, tenant):
        o = OrderFactory()

        resp = api_client.post(
            URL_UNFINALIZE,
            {"model": "Order", "ids": [str(o.id)]},
            format="json",
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_missing_model_returns_400(self, api_client, tenant):
        resp = api_client.post(
            URL_UNFINALIZE,
            {"ids": ["some-id"]},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


# ---------------------------------------------------------------------------
# BulkFinalizeView / BulkUnfinalizeView — request validation and role gate
# ---------------------------------------------------------------------------
def _client_with_roles(*roles: str) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=JasminUserFactory(roles=list(roles)))
    return client


@pytest.mark.django_db
class TestBulkFinalizeModelGate:
    """Both generic endpoints are IsStaff, but only forecast / harvest stay
    open to every staff role. Offers, the one-way reseller documents, their
    line models and ShareContent need office — the gate the offers' other
    writes and the dedicated documents and share-content endpoints already
    apply. The body is validated
    by the declared request serializer, so a bad model / app_label / id is a
    400 instead of a 500."""

    @pytest.mark.parametrize("role", ["gardener", "staff"])
    def test_non_office_role_cannot_finalize_an_invoice(self, tenant, role):
        invoice = _finalizable_invoice(tenant)

        resp = _client_with_roles(role).post(
            URL_FINALIZE,
            {"model": "InvoiceReseller", "ids": [str(invoice.id)]},
            format="json",
        )

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "forbidden"
        invoice.refresh_from_db()
        assert invoice.is_finalized is False

    @pytest.mark.parametrize("role", ["office", "management"])
    def test_office_role_can_finalize_an_invoice(self, tenant, role):
        invoice = _finalizable_invoice(tenant)

        resp = _client_with_roles(role).post(
            URL_FINALIZE,
            {"model": "invoicereseller", "ids": [str(invoice.id)]},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["finalized_count"] == 1
        invoice.refresh_from_db()
        assert invoice.is_finalized is True

    @pytest.mark.parametrize("role", ["gardener", "staff"])
    @pytest.mark.parametrize(
        ("url", "is_finalized"), [(URL_FINALIZE, False), (URL_UNFINALIZE, True)]
    )
    def test_non_office_role_cannot_publish_or_withdraw_an_offer(
        self, tenant, role, url, is_finalized
    ):
        offer = OfferFactory(price_1=Decimal("2.00"), is_finalized=is_finalized)

        resp = _client_with_roles(role).post(
            url, {"model": "offer", "ids": [str(offer.id)]}, format="json"
        )

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "forbidden"
        offer.refresh_from_db()
        assert offer.is_finalized is is_finalized

    @pytest.mark.parametrize("role", ["office", "management", "admin"])
    def test_office_role_can_publish_and_withdraw_an_offer(self, tenant, role):
        """The Offers page sends the lowercase name with app_label
        "commissioning"."""
        offer = OfferFactory(price_1=Decimal("2.00"))
        client = _client_with_roles(role)
        body = {"model": "offer", "app_label": "commissioning", "ids": [str(offer.id)]}

        published = client.post(URL_FINALIZE, body, format="json")

        assert published.status_code == status.HTTP_200_OK
        assert published.data["finalized_count"] == 1
        offer.refresh_from_db()
        assert offer.is_finalized is True

        withdrawn = client.post(URL_UNFINALIZE, body, format="json")

        assert withdrawn.status_code == status.HTTP_200_OK
        offer.refresh_from_db()
        assert offer.is_finalized is False

    @pytest.mark.parametrize("url", [URL_FINALIZE, URL_UNFINALIZE])
    @pytest.mark.parametrize(
        "model",
        [
            "Offer",
            "Order",
            "DeliveryNoteReseller",
            "DeliveryNoteContent",
            "InvoiceResellerContent",
            "CrateOrderContent",
            "ShareContent",
        ],
    )
    def test_staff_role_refused_office_only_models_before_lookup(
        self, tenant, url, model
    ):
        """Refused before any row is looked up: an unknown id gives 403, not
        404, so the caller learns nothing about which ids exist."""
        resp = _client_with_roles("staff").post(
            url, {"model": model, "ids": ["missing-id"]}, format="json"
        )

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "forbidden"

    @pytest.mark.parametrize(
        ("role", "factory", "model"),
        [
            ("staff", ForecastFactory, "forecast"),
            ("gardener", ForecastFactory, "forecast"),
            ("gardener", HarvestFactory, "harvest"),
        ],
    )
    def test_staff_roles_can_finalize_staff_models(self, tenant, role, factory, model):
        """The live callers: the Forecast and Harvest pages send these
        lowercase names with app_label "commissioning".

        On Monday of week 15/2026 the factories' week 15 is the current week,
        which the forecast and harvest finalize do not refuse as read-only."""
        with time_machine.travel(datetime.datetime(2026, 4, 6, 12, 0), tick=False):
            obj = factory()

            resp = _client_with_roles(role).post(
                URL_FINALIZE,
                {"model": model, "app_label": "commissioning", "ids": [str(obj.id)]},
                format="json",
            )

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["finalized_count"] == 1
        obj.refresh_from_db()
        assert obj.is_finalized is True

    def test_gardener_can_unfinalize_a_harvest(self, tenant):
        """On Monday of week 15/2026 the factory's week 15 is the current week,
        which the harvest unfinalize does not refuse as read-only."""
        with time_machine.travel(datetime.datetime(2026, 4, 6, 12, 0), tick=False):
            harvest = HarvestFactory()
            type(harvest).objects.filter(pk=harvest.pk).update(is_finalized=True)

            resp = _client_with_roles("gardener").post(
                URL_UNFINALIZE,
                {"model": "harvest", "ids": [str(harvest.id)]},
                format="json",
            )

        assert resp.status_code == status.HTTP_200_OK
        harvest.refresh_from_db()
        assert harvest.is_finalized is False

    def test_unfinalize_of_a_one_way_model_is_still_refused(self, api_client, tenant):
        invoice = _finalizable_invoice(tenant)
        finalize = api_client.post(
            URL_FINALIZE,
            {"model": "invoicereseller", "ids": [str(invoice.id)]},
            format="json",
        )
        assert finalize.status_code == status.HTTP_200_OK

        resp = api_client.post(
            URL_UNFINALIZE,
            {"model": "invoicereseller", "ids": [str(invoice.id)]},
            format="json",
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "finalize.one_way_model"
        assert resp.data["message"].startswith("InvoiceReseller documents")
        invoice.refresh_from_db()
        assert invoice.is_finalized is True

    @pytest.mark.parametrize("url", [URL_FINALIZE, URL_UNFINALIZE])
    @pytest.mark.parametrize(
        "model", ["member", "Member", 5, True, ["offer"], {"name": "offer"}]
    )
    def test_invalid_model_returns_400(self, api_client, tenant, url, model):
        """An unknown name, a real model without finalization, and a non-string
        are all refused as ``finalize.model_invalid`` (400) instead of escaping
        as LookupError / ValueError / AttributeError."""
        resp = api_client.post(url, {"model": model, "ids": ["x"]}, format="json")

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "finalize.model_invalid"
        assert resp.data["field"] == "model"

    @pytest.mark.parametrize("url", [URL_FINALIZE, URL_UNFINALIZE])
    @pytest.mark.parametrize("app_label", ["payments", "", ["commissioning"], {}])
    def test_app_label_other_than_commissioning_returns_400(
        self, api_client, tenant, url, app_label
    ):
        """Any app_label other than "commissioning" is a 400 — an unhashable one
        must not escape as a TypeError (a 500)."""
        resp = api_client.post(
            url,
            {"model": "offer", "app_label": app_label, "ids": ["x"]},
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "finalize.app_label_invalid"
        assert resp.data["field"] == "app_label"

    @pytest.mark.parametrize("url", [URL_FINALIZE, URL_UNFINALIZE])
    @pytest.mark.parametrize("bad_id", [None, {"id": "x"}, ["x"], True, 123, ""])
    def test_non_string_id_returns_400(self, api_client, tenant, url, bad_id):
        resp = api_client.post(
            url, {"model": "offer", "ids": ["ok-id", bad_id]}, format="json"
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "finalize.ids_invalid"
        assert resp.data["field"] == "ids"

    def test_finalizable_model_names_match_the_model_registry(self):
        """Drift guard: the serializer's model choices are exactly the models
        that carry FinalizableMixin, so a new finalizable model can't be
        silently unreachable (or a removed one still offered)."""
        from django.apps import apps

        from apps.commissioning.models.mixin import FinalizableMixin
        from apps.commissioning.serializers.finalize_serializer import (
            FINALIZABLE_MODEL_NAMES,
        )

        finalizable = [m for m in apps.get_models() if issubclass(m, FinalizableMixin)]
        assert {m._meta.app_label for m in finalizable} == {"commissioning"}
        assert set(FINALIZABLE_MODEL_NAMES) == {m._meta.model_name for m in finalizable}


# ---------------------------------------------------------------------------
# BulkFinalizeShareContentView
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestBulkFinalizeShareContentView:
    def _make_composite_id(self, sc):
        return f"{sc.share.year}_{sc.share.delivery_week}_{sc.share_article_id}_{sc.unit}_{sc.size}"

    def test_finalizes_share_content(self, api_client, tenant):
        variation = ShareTypeVariationFactory()
        article = ShareArticleFactory()
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            share_type_variation=variation,
        )
        sc = ShareContentFactory(
            share=share,
            share_article=article,
            unit="KG",
            size="M",
        )
        cid = self._make_composite_id(sc)

        resp = api_client.post(
            URL_FINALIZE_SC,
            {"ids": [cid]},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["finalized_count"] >= 1
        assert "finalization_status" in resp.data

    @pytest.mark.parametrize(
        ("article_bulk", "station_bulk", "frozen_bulk"),
        [(20, 10, 30), (None, None, 0)],
    )
    def test_freezes_the_packing_buffers_the_row_gets(
        self, api_client, tenant, article_bulk, station_bulk, frozen_bulk
    ):
        """The row keeps its article's commissioning-list buffer, and its
        article's and station's bulk buffers together."""
        sc = ShareContentFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=15,
                share_type_variation=ShareTypeVariationFactory(),
            ),
            share_article=ShareArticleFactory(
                percentage_added_to_commissioning_list_packing=8,
                percentage_added_to_bulk_packing_list=article_bulk,
            ),
            delivery_station__percentage_added_to_bulk_packing_list=station_bulk,
        )

        resp = api_client.post(
            URL_FINALIZE_SC, {"ids": [self._make_composite_id(sc)]}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        sc.refresh_from_db()
        assert sc.percentage_added_to_commissioning_list_packing == 8
        assert sc.percentage_added_to_bulk_packing_list == frozen_bulk

    def test_empty_ids_returns_400(self, api_client, tenant):
        resp = api_client.post(URL_FINALIZE_SC, {"ids": []}, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.parametrize("bad_id", [123, None, {"id": "x"}])
    def test_non_string_id_returns_400(self, api_client, tenant, bad_id):
        """A non-string composite id is refused before it reaches ``.split``."""
        resp = api_client.post(
            URL_FINALIZE_SC, {"ids": ["2026_15_abc_KG_M", bad_id]}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "bulk.ids_invalid"
        assert resp.data["field"] == "ids"

    def test_nonexistent_ids_returns_404(self, api_client, tenant):
        resp = api_client.post(
            URL_FINALIZE_SC,
            {"ids": ["9999_99_nonexistent_KG_M"]},
            format="json",
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def _make_share_content(self, week, article=None):
        share = ShareFactory(
            year=2026,
            delivery_week=week,
            share_type_variation=ShareTypeVariationFactory(),
        )
        return ShareContentFactory(
            share=share,
            share_article=article or ShareArticleFactory(),
            unit="KG",
            size="M",
        )

    def test_partial_success_malformed_id_returns_207(self, api_client, tenant):
        """A valid composite id alongside a malformed one yields 207, the bad
        id in errors[], and the good group still finalized."""
        sc = self._make_share_content(week=15)
        good_cid = self._make_composite_id(sc)

        resp = api_client.post(
            URL_FINALIZE_SC,
            {"ids": [good_cid, "not-a-valid-composite-id"]},
            format="json",
        )

        assert resp.status_code == status.HTTP_207_MULTI_STATUS
        assert resp.data["finalized_count"] == 1
        assert len(resp.data["errors"]) == 1
        sc.refresh_from_db()
        assert sc.is_finalized is True

    def test_db_error_in_one_item_does_not_abort_batch(self, api_client, tenant):
        """Non-vacuous savepoint guard: one item hits a REAL
        transaction-aborting DB error (not a mocked raise). Without the
        per-item ``with transaction.atomic()`` savepoint the outer atomic is
        poisoned and the whole batch (incl. the final finalization_status
        query) fails with a 500; with it, the good item still finalizes, the
        bad one lands in errors[], and the response is built (207)."""
        # One Share + two distinct articles → two distinct composite groups
        # without spawning a second ShareTypeVariation (which would collide on
        # the SharesDeliveryDay one-open-per-day-number constraint).
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            share_type_variation=ShareTypeVariationFactory(),
        )
        good_sc = ShareContentFactory(
            share=share, share_article=ShareArticleFactory(), unit="KG", size="M"
        )
        bad_sc = ShareContentFactory(
            share=share, share_article=ShareArticleFactory(), unit="KG", size="M"
        )
        good_cid = self._make_composite_id(good_sc)
        bad_cid = self._make_composite_id(bad_sc)

        original_finalize = ShareContent.finalize

        def boom(self, user=None):
            if self.pk == bad_sc.pk:
                # A genuine Postgres error (division by zero) that aborts the
                # transaction — a bare Python ``raise`` would not exercise the
                # savepoint, since it doesn't poison the connection.
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1 / 0")
            return original_finalize(self, user=user)

        with patch.object(ShareContent, "finalize", boom):
            resp = api_client.post(
                URL_FINALIZE_SC,
                {"ids": [bad_cid, good_cid]},
                format="json",
            )

        assert resp.status_code == status.HTTP_207_MULTI_STATUS
        (bad_error,) = [e for e in resp.data["errors"] if e["id"] == str(bad_sc.id)]
        # The database's own text stays on the server.
        assert bad_error["code"] == "bulk.item_failed"
        assert "division by zero" not in bad_error["error"]
        # The response was still produced (outer transaction NOT poisoned) and
        # the good group finalized despite the sibling's DB error.
        assert "finalization_status" in resp.data
        good_sc.refresh_from_db()
        assert good_sc.is_finalized is True
        bad_sc.refresh_from_db()
        assert bad_sc.is_finalized is False


# ---------------------------------------------------------------------------
# BulkUnfinalizeShareContentView
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestBulkUnfinalizeShareContentView:
    def _make_composite_id(self, sc):
        return f"{sc.share.year}_{sc.share.delivery_week}_{sc.share_article_id}_{sc.unit}_{sc.size}"

    def test_unfinalizes_share_content(self, api_client, tenant):
        variation = ShareTypeVariationFactory()
        article = ShareArticleFactory()
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            share_type_variation=variation,
        )
        sc = ShareContentFactory(
            share=share,
            share_article=article,
            unit="KG",
            size="M",
        )
        # Finalize first
        type(sc).objects.filter(pk=sc.pk).update(is_finalized=True)

        cid = self._make_composite_id(sc)
        resp = api_client.post(
            URL_UNFINALIZE_SC,
            {"ids": [cid]},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert "finalization_status" in resp.data

    def test_lets_the_packing_buffers_follow_the_article_again(
        self, api_client, tenant
    ):
        sc = ShareContentFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=15,
                share_type_variation=ShareTypeVariationFactory(),
            ),
            share_article=ShareArticleFactory(percentage_added_to_bulk_packing_list=20),
        )
        sc.finalize()

        resp = api_client.post(
            URL_UNFINALIZE_SC, {"ids": [self._make_composite_id(sc)]}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        sc.refresh_from_db()
        assert sc.is_finalized is False
        assert sc.percentage_added_to_commissioning_list_packing is None
        assert sc.percentage_added_to_bulk_packing_list is None

    def test_empty_ids_returns_400(self, api_client, tenant):
        resp = api_client.post(URL_UNFINALIZE_SC, {"ids": []}, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.parametrize("bad_id", [123, None, {"id": "x"}])
    def test_non_string_id_returns_400(self, api_client, tenant, bad_id):
        """A non-string composite id is refused before it reaches ``.split``."""
        resp = api_client.post(
            URL_UNFINALIZE_SC, {"ids": ["2026_15_abc_KG_M", bad_id]}, format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "bulk.ids_invalid"
        assert resp.data["field"] == "ids"

    def test_partial_success_malformed_id_returns_207(self, api_client, tenant):
        """A valid (finalized) composite id alongside a malformed one yields
        207 and the bad id in errors[]; the good group is unfinalized."""
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            share_type_variation=ShareTypeVariationFactory(),
        )
        sc = ShareContentFactory(
            share=share, share_article=ShareArticleFactory(), unit="KG", size="M"
        )
        type(sc).objects.filter(pk=sc.pk).update(is_finalized=True)
        good_cid = self._make_composite_id(sc)

        resp = api_client.post(
            URL_UNFINALIZE_SC,
            {"ids": [good_cid, "not-a-valid-composite-id"]},
            format="json",
        )

        assert resp.status_code == status.HTTP_207_MULTI_STATUS
        assert len(resp.data["errors"]) == 1
        assert resp.data["errors"][0]["code"] == "share_content.invalid_composite_id"
        sc.refresh_from_db()
        assert sc.is_finalized is False

    def test_a_database_error_reaches_the_client_only_as_a_code(
        self, api_client, tenant
    ):
        sc = ShareContentFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=15,
                share_type_variation=ShareTypeVariationFactory(),
            ),
            share_article=ShareArticleFactory(),
            unit="KG",
            size="M",
        )
        type(sc).objects.filter(pk=sc.pk).update(is_finalized=True)

        with patch.object(
            ShareContent,
            "unfinalize",
            side_effect=DatabaseError('constraint "secret_constraint" violated'),
        ):
            resp = api_client.post(
                URL_UNFINALIZE_SC,
                {"ids": [self._make_composite_id(sc)]},
                format="json",
            )

        assert resp.status_code == status.HTTP_207_MULTI_STATUS
        assert resp.data["errors"] == [
            {
                "id": str(sc.id),
                "error": "This item could not be processed.",
                "code": "bulk.item_failed",
            }
        ]

    def test_a_model_validation_message_reaches_the_client(self, api_client, tenant):
        """A model's ``clean()`` writes its messages for the user."""
        sc = ShareContentFactory(
            share=ShareFactory(
                year=2026,
                delivery_week=15,
                share_type_variation=ShareTypeVariationFactory(),
            ),
            share_article=ShareArticleFactory(),
            unit="KG",
            size="M",
        )
        type(sc).objects.filter(pk=sc.pk).update(is_finalized=True)

        with patch.object(
            ShareContent,
            "unfinalize",
            side_effect=DjangoValidationError(
                ["The amount is missing.", "The unit is missing."]
            ),
        ):
            resp = api_client.post(
                URL_UNFINALIZE_SC,
                {"ids": [self._make_composite_id(sc)]},
                format="json",
            )

        assert resp.status_code == status.HTTP_207_MULTI_STATUS
        assert resp.data["errors"] == [
            {
                "id": str(sc.id),
                "error": "The amount is missing. The unit is missing.",
                "code": "validation_error",
            }
        ]


@pytest.mark.django_db
class TestFreezeBuffersOfFinalizedRowsMigration:
    def test_freezes_todays_buffers_on_the_finalized_rows_only(self, tenant):
        migration = importlib.import_module(
            "apps.commissioning.migrations.0048_sharecontent_packing_buffers"
        )
        share = ShareFactory(
            year=2026,
            delivery_week=15,
            share_type_variation=ShareTypeVariationFactory(),
        )
        article = ShareArticleFactory(
            percentage_added_to_commissioning_list_packing=8,
            percentage_added_to_bulk_packing_list=20,
        )
        finalized = ShareContentFactory(
            share=share,
            share_article=article,
            delivery_station__percentage_added_to_bulk_packing_list=10,
        )
        without_bulk_buffer = ShareContentFactory(
            share=share,
            share_article=ShareArticleFactory(
                percentage_added_to_commissioning_list_packing=0,
                percentage_added_to_bulk_packing_list=None,
            ),
        )
        still_open = ShareContentFactory(share=share, share_article=article)
        ShareContent.objects.filter(
            pk__in=[finalized.pk, without_bulk_buffer.pk]
        ).update(is_finalized=True)

        migration.freeze_buffers_of_finalized_rows(django_apps, None)

        buffers = {
            row.pk: (
                row.percentage_added_to_commissioning_list_packing,
                row.percentage_added_to_bulk_packing_list,
            )
            for row in ShareContent.objects.filter(share=share)
        }
        assert buffers == {
            finalized.pk: (8, 30),
            without_bulk_buffer.pk: (0, 0),
            still_open.pk: (None, None),
        }


# ---------------------------------------------------------------------------
# _get_finalization_status (batched aggregation / empty group)
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestGetFinalizationStatus:
    def _composite_id(self, sc):
        return f"{sc.share.year}_{sc.share.delivery_week}_{sc.share_article_id}_{sc.unit}_{sc.size}"

    def _share(self):
        # A single Share (one ShareTypeVariation → one SharesDeliveryDay).
        # Distinct composite groups are then made by varying the ShareArticle,
        # which avoids the one-open-per-day-number overlap that creating
        # multiple variations would trigger.
        return ShareFactory(
            year=2026,
            delivery_week=10,
            share_type_variation=ShareTypeVariationFactory(),
        )

    def test_fully_finalized_group_is_true(self, tenant):
        sc = ShareContentFactory(
            share=self._share(),
            share_article=ShareArticleFactory(),
            unit="KG",
            size="M",
        )
        type(sc).objects.filter(pk=sc.pk).update(is_finalized=True)
        cid = self._composite_id(sc)
        assert _get_finalization_status([cid]) == {cid: True}

    def test_partially_finalized_group_is_false(self, tenant):
        # Two ShareContent rows sharing the SAME share/article/unit/size form
        # one composite group (the group key ignores delivery_station, which
        # the factory varies — so the unique constraint still permits two
        # rows). Only one is finalized → the group is not fully finalized.
        share = self._share()
        article = ShareArticleFactory()
        sc_a = ShareContentFactory(
            share=share, share_article=article, unit="KG", size="M"
        )
        ShareContentFactory(share=share, share_article=article, unit="KG", size="M")
        type(sc_a).objects.filter(pk=sc_a.pk).update(is_finalized=True)

        cid = self._composite_id(sc_a)
        assert _get_finalization_status([cid]) == {cid: False}

    def test_unknown_group_is_false(self, tenant):
        # Well-formed composite id, zero matching rows (empty group).
        assert _get_finalization_status(["2026_52_nope_KG_M"]) == {
            "2026_52_nope_KG_M": False
        }

    def test_malformed_id_is_false(self, tenant):
        assert _get_finalization_status(["garbage"]) == {"garbage": False}

    def test_two_ids_parsing_to_same_group_both_resolve(self, tenant):
        # Two distinct id strings that int()-parse to the SAME group key (here a
        # leading-zero week) must BOTH receive the group's verdict — neither may
        # shadow the other (the per-input-id mapping, not per-group-key).
        sc = ShareContentFactory(
            share=self._share(),
            share_article=ShareArticleFactory(),
            unit="KG",
            size="M",
        )
        type(sc).objects.filter(pk=sc.pk).update(is_finalized=True)
        canonical = self._composite_id(sc)
        variant = (
            f"{sc.share.year}_0{sc.share.delivery_week}"
            f"_{sc.share_article_id}_{sc.unit}_{sc.size}"
        )
        assert canonical != variant
        result = _get_finalization_status([canonical, variant])
        assert result[canonical] is True
        assert result[variant] is True

    def test_single_query_regardless_of_id_count(self, tenant):
        # A batched aggregation, not 1-2 queries per id.
        # Six distinct composite groups off one Share (distinct articles).
        share = self._share()
        scs = [
            ShareContentFactory(
                share=share, share_article=ShareArticleFactory(), unit="KG", size="M"
            )
            for _ in range(6)
        ]
        for sc in scs:
            type(sc).objects.filter(pk=sc.pk).update(is_finalized=True)
        ids = [self._composite_id(sc) for sc in scs]

        with CaptureQueriesContext(connection) as ctx:
            result = _get_finalization_status(ids)
        assert all(result[cid] for cid in ids)
        # One aggregation query (allow a tiny margin for any savepoint noise);
        # a per-id lookup would issue ~2 × len(ids).
        assert len(ctx.captured_queries) <= 2
