"""A line of a delivery note or an invoice is either part of what gets finalized,
or its write is refused.

Finalizing locks the document before it reads (and, for an invoice, hashes) the
lines; every line write locks the document before it writes and reads there
whether it is final (``finalize_utils.lock_open_document``). The writes here
meet a document that is finalized after they looked it up and before their
lock: the interleaving of an open invoice modal and a colleague's bulk finalize.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from unittest.mock import patch
from urllib.parse import urlencode

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status

from apps.commissioning.errors import (
    CommissioningError,
    FinalizedError,
    InvoiceNotFound,
)
from apps.commissioning.models import (
    CrateContentInvoiceReseller,
    CrateDeliveryNoteContent,
    DeliveryNoteContent,
    InvoiceReseller,
    InvoiceResellerContent,
)
from apps.commissioning.services.delivery_note_service import DeliveryNoteService
from apps.commissioning.services.invoice_hash import compute_document_hash
from apps.commissioning.services.invoice_service import InvoiceService
from apps.commissioning.tests.factories import (
    CrateFactory,
    DeliveryNoteResellerFactory,
    InvoiceResellerFactory,
    OrderContentFactory,
    OrderFactory,
    ShareArticleFactory,
)

TAX = Decimal("7.00")


@dataclass
class _Line:
    """A line on a draft document, and how the office's requests write it."""

    document: Any
    row: Any
    code: str
    finalize: Callable[[Any], Any]
    create: Callable[[Any], Any]
    update: Callable[[Any], Any]
    delete: Callable[[Any], Any]

    def stored(self) -> list[tuple[str, Decimal]]:
        rows = type(self.row).objects.order_by("pk")
        return [(row.pk, row.amount) for row in rows]


def _article_line(basename: str, field: str, model: Any, document: Any) -> dict:
    row = model.objects.create(
        **{field: document},
        share_article=ShareArticleFactory(),
        unit="KG",
        size="M",
        amount=Decimal("5"),
        price_per_unit=Decimal("2.00"),
        tax_rate=TAX,
    )
    detail = reverse(f"{basename}-detail", args=[row.pk])
    body = {
        field: document.pk,
        "share_article": ShareArticleFactory().pk,
        "unit": "KG",
        "size": "M",
        "amount": "3",
        "price_per_unit": "1.00",
        "tax_rate": "7.00",
    }
    return {
        "row": row,
        "create": lambda api: api.post(
            reverse(f"{basename}-list"), body, format="json"
        ),
        "update": lambda api: api.patch(detail, {"amount": "9"}, format="json"),
        "delete": lambda api: api.delete(detail),
    }


def _crate_line(basename: str, field: str, model: Any, document: Any) -> dict:
    crate = CrateFactory()
    row = model.objects.create(
        **{field: document},
        crate_type=crate,
        amount=5,
        price_per_unit=Decimal("2.00"),
        rabatt=0,
        tax_rate=TAX,
    )
    detail = reverse(f"{basename}-detail", args=[f"{crate.pk}_{row.pk}"])
    names = {f"{field}_id": document.pk, "crate_type": crate.pk}
    return {
        "row": row,
        "create": lambda api: api.post(
            reverse(f"{basename}-list"), {**names, "amount": 3}, format="json"
        ),
        "update": lambda api: api.patch(detail, {**names, "amount": 9}, format="json"),
        "delete": lambda api: api.delete(f"{detail}?{urlencode(names)}"),
    }


@pytest.fixture(
    params=["invoice", "invoice_crates", "delivery_note", "delivery_note_crates"]
)
def line(request, tenant) -> _Line:
    if request.param.startswith("invoice"):
        document = InvoiceResellerFactory()
        code, finalize = "invoice.already_finalized", InvoiceService.finalize_invoice
        written = (
            _article_line(
                "invoice_contents", "invoice", InvoiceResellerContent, document
            )
            if request.param == "invoice"
            else _crate_line(
                "crate_invoice_content",
                "invoice",
                CrateContentInvoiceReseller,
                document,
            )
        )
    else:
        document = DeliveryNoteResellerFactory()
        code = "delivery_note.already_finalized"
        finalize = DeliveryNoteService.finalize_delivery_note
        written = (
            _article_line(
                "delivery_note_contents", "delivery_note", DeliveryNoteContent, document
            )
            if request.param == "delivery_note"
            else _crate_line(
                "crate_delivery_note_content",
                "delivery_note",
                CrateDeliveryNoteContent,
                document,
            )
        )
    return _Line(document=document, code=code, finalize=finalize, **written)


def _finalized_before_the_lock(document: Any) -> Any:
    """Finalize ``document`` when a write is about to lock it."""
    manager = type(document).objects
    select_for_update = manager.select_for_update
    fired: list[bool] = []

    def finalized_meanwhile(*args: Any, **kwargs: Any) -> Any:
        if not fired:
            fired.append(True)
            manager.filter(pk=document.pk).update(is_finalized=True)
        return select_for_update(*args, **kwargs)

    return patch.object(manager, "select_for_update", side_effect=finalized_meanwhile)


@pytest.mark.django_db
class TestLineWritesOfADocumentBeingFinalized:
    @pytest.mark.parametrize("write", ["create", "update", "delete"])
    def test_the_write_is_refused_and_changes_nothing(self, api_client, line, write):
        before = line.stored()

        with _finalized_before_the_lock(line.document) as lock:
            response = getattr(line, write)(api_client)

        assert lock.called
        assert response.status_code == status.HTTP_409_CONFLICT, response.data
        assert response.data["code"] == line.code
        assert line.stored() == before

    @pytest.mark.parametrize("write", ["create", "update", "delete"])
    def test_an_open_document_takes_the_write(self, api_client, line, write):
        before = line.stored()

        response = getattr(line, write)(api_client)

        assert status.is_success(response.status_code), response.data
        assert line.stored() != before


def _sequences_locked(captured: CaptureQueriesContext) -> list[str]:
    """The documents whose numbering sequence was locked, in that order."""
    names = [
        found[1]
        for query in captured.captured_queries
        if (found := re.search(r"numbered_doc:(\w+)", query["sql"]))
    ]
    return list(dict.fromkeys(names))


@pytest.mark.django_db
class TestLockOrderOfTheBulkViews:
    """Invoice, delivery note, order: two requests that create invoices at once
    wait for each other in turn, whichever of their delivery notes exist."""

    IN_ORDER = ["InvoiceReseller", "DeliveryNoteReseller", "Order"]

    def test_an_invoice_from_an_order_without_a_delivery_note(self, api_client, tenant):
        line = OrderContentFactory(order=OrderFactory())

        with CaptureQueriesContext(connection) as captured:
            response = api_client.post(
                reverse("bulk_create_documents_from_orders"),
                {"ids": [line.order_id], "model": "invoice"},
                format="json",
            )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert _sequences_locked(captured) == self.IN_ORDER

    def test_a_summary_invoice_over_a_draft_delivery_note(self, api_client, tenant):
        delivery_note = DeliveryNoteResellerFactory()
        _article_line(
            "delivery_note_contents",
            "delivery_note",
            DeliveryNoteContent,
            delivery_note,
        )

        with CaptureQueriesContext(connection) as captured:
            response = api_client.post(
                reverse("bulk_create_summary_invoice_from_orders"),
                {"ids": [delivery_note.order_id]},
                format="json",
            )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert _sequences_locked(captured)[:2] == self.IN_ORDER[:2]


@pytest.mark.django_db
class TestDeletingADraft:
    """The document's row is locked before its lines go, as a line write does."""

    @staticmethod
    def _assert_document_locked_first(captured: CaptureQueriesContext, line: _Line):
        sqls = [query["sql"] for query in captured.captured_queries]
        document_row = next(
            i
            for i, sql in enumerate(sqls)
            if "FOR UPDATE" in sql
            and f'FROM "{type(line.document)._meta.db_table}"' in sql
        )
        lines_deleted = next(
            i
            for i, sql in enumerate(sqls)
            if sql.startswith(f'DELETE FROM "{type(line.row)._meta.db_table}"')
        )
        assert document_row < lines_deleted

    def test_through_its_own_endpoint(self, api_client, line):
        basename = (
            "invoices"
            if isinstance(line.document, InvoiceReseller)
            else "delivery_notes"
        )

        with CaptureQueriesContext(connection) as captured:
            response = api_client.delete(
                reverse(f"{basename}-detail", args=[line.document.pk])
            )

        assert response.status_code == status.HTTP_204_NO_CONTENT, response.data
        self._assert_document_locked_first(captured, line)

    @pytest.mark.parametrize(
        "line", ["delivery_note", "delivery_note_crates"], indirect=True
    )
    def test_through_the_bulk_endpoint(self, api_client, line):
        with CaptureQueriesContext(connection) as captured:
            response = api_client.post(
                reverse("bulk_delete_documents"),
                {"ids": [line.document.order_id], "model": "delivery_note"},
                format="json",
            )

        assert response.status_code == status.HTTP_200_OK, response.data
        self._assert_document_locked_first(captured, line)


@pytest.mark.django_db
class TestFinalizingADocument:
    def test_locks_the_sequence_then_the_document_then_reads_the_lines(self, line):
        document_table = f'FROM "{type(line.document)._meta.db_table}"'
        lines_table = f'FROM "{type(line.row)._meta.db_table}"'

        with CaptureQueriesContext(connection) as captured:
            line.finalize(line.document)

        sqls = [query["sql"] for query in captured.captured_queries]
        sequence = next(
            i
            for i, sql in enumerate(sqls)
            if f"numbered_doc:{type(line.document).__name__}" in sql
        )
        document_row = next(
            i
            for i, sql in enumerate(sqls)
            if "FOR UPDATE" in sql and document_table in sql
        )
        lines_read = next(i for i, sql in enumerate(sqls) if lines_table in sql)
        assert sequence < document_row < lines_read

    def test_refuses_a_document_emptied_since_it_was_loaded(self, line):
        manager = type(line.document).objects
        select_for_update = manager.select_for_update

        def emptied_meanwhile(*args: Any, **kwargs: Any) -> Any:
            type(line.row).objects.filter(pk=line.row.pk).delete()
            return select_for_update(*args, **kwargs)

        with (
            patch.object(manager, "select_for_update", side_effect=emptied_meanwhile),
            pytest.raises(CommissioningError) as raised,
        ):
            line.finalize(line.document)

        assert raised.value.code in ("invoice.empty", "delivery_note.empty")
        assert not manager.get(pk=line.document.pk).is_finalized

    def test_refuses_a_document_finalized_since_it_was_loaded(self, line):
        stale = type(line.document).objects.get(pk=line.document.pk)
        line.finalize(line.document)
        number = line.document.number

        with pytest.raises(FinalizedError) as raised:
            line.finalize(stale)

        assert raised.value.code == line.code
        line.document.refresh_from_db()
        assert line.document.number == number

    def test_an_invoice_is_hashed_with_the_lines_as_they_stand(self, tenant):
        invoice = InvoiceResellerFactory()
        row = _article_line(
            "invoice_contents", "invoice", InvoiceResellerContent, invoice
        )["row"]
        stale = InvoiceReseller.objects.prefetch_related("items").get(pk=invoice.pk)
        InvoiceResellerContent.objects.filter(pk=row.pk).update(amount=Decimal("8"))

        InvoiceService.finalize_invoice(stale)

        stored = InvoiceReseller.objects.get(pk=invoice.pk)
        assert stored.document_hash == compute_document_hash(stored)

    def test_an_invoice_deleted_meanwhile_is_not_found(self, tenant):
        invoice = InvoiceResellerFactory()
        _article_line("invoice_contents", "invoice", InvoiceResellerContent, invoice)
        select_for_update = InvoiceReseller.objects.select_for_update

        def deleted_meanwhile(*args: Any, **kwargs: Any) -> Any:
            InvoiceReseller.objects.filter(pk=invoice.pk).delete()
            return select_for_update(*args, **kwargs)

        with (
            patch.object(
                InvoiceReseller.objects,
                "select_for_update",
                side_effect=deleted_meanwhile,
            ),
            pytest.raises(InvoiceNotFound),
        ):
            InvoiceService.finalize_invoice(invoice)
