"""Deleting a user keeps every commissioning row and only empties the columns
naming who created, cancelled, finalized or applied it.

On a finalized document the ``*_finalized_protect`` trigger lets exactly that
through: ``created_by_id`` / ``finalized_by_id`` may become NULL, but never
another person, and no other column may change along with them. The Python layer
(``save()`` / ``QuerySet.update()``) refuses even the clearing.
"""

from __future__ import annotations

import importlib
from decimal import Decimal
from typing import NamedTuple

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, models, transaction
from django.db.models.fields.reverse_related import ForeignObjectRel
from django.utils import timezone

from apps.commissioning.errors import FinalizedError
from apps.commissioning.models import (
    CrateOrderContent,
    DeliveryNoteReseller,
    ExternalShareDemand,
    InvoiceReseller,
    Order,
    ShareImportBatch,
)
from apps.commissioning.services.delivery_note_service import DeliveryNoteService
from apps.commissioning.services.invoice_hash import find_drifted_invoices
from apps.commissioning.services.invoice_service import InvoiceService
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    CrateFactory,
    DeliveryStationDayFactory,
    HarvestFactory,
    JasminUserFactory,
    MemberFactory,
    OfferFactory,
    OrderContentFactory,
    OrderFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)

_M0002 = importlib.import_module(
    "apps.commissioning.migrations.0002_finalized_protection_and_reference_data"
)
_M0024 = importlib.import_module(
    "apps.commissioning.migrations.0024_content_parent_move_protection"
)
_M0055 = importlib.import_module(
    "apps.commissioning.migrations.0055_finalized_rows_release_deleted_users"
)


class Documents(NamedTuple):
    order: Order
    delivery_note: DeliveryNoteReseller
    invoice: InvoiceReseller

    def rows(self) -> list[models.Model]:
        """The three documents with their article and crate lines."""
        return [
            self.order,
            *self.order.ordercontent_set.all(),
            *self.order.crateordercontent_set.all(),
            self.delivery_note,
            *self.delivery_note.items.all(),
            *self.delivery_note.crate_items.all(),
            *_invoice_rows(self.invoice),
        ]


def _invoice_rows(invoice: InvoiceReseller) -> list[models.Model]:
    return [invoice, *invoice.items.all(), *invoice.crate_items.all()]


def _finalized_documents(user, week: int = 15, notes: str | None = None) -> Documents:
    """Order -> delivery note -> invoice with one article and one crate line
    each, all created and finalized by ``user``. ``notes`` is written on every
    line before its document is finalized."""
    order = OrderFactory(
        reseller=ResellerFactory(),
        year=2026,
        delivery_week=week,
        day_number=2,
        created_by=user,
    )
    OrderContentFactory(
        order=order,
        share_article=ShareArticleFactory(),
        amount=Decimal("2"),
        price_per_unit=Decimal("3.00"),
        tax_rate=Decimal("7.00"),
        unit="KG",
        size="M",
        note=notes,
    )
    CrateOrderContent.objects.create(
        order=order,
        crate_type=CrateFactory(),
        amount=2,
        price_per_unit=Decimal("1.50"),
        tax_rate=Decimal("19.00"),
        note=notes,
    )
    delivery_note = DeliveryNoteService.create_from_order(order=order, user=user)
    delivery_note.items.update(note=notes)
    delivery_note.crate_items.update(note=notes)
    DeliveryNoteService.finalize_delivery_note(delivery_note, user=user)
    invoice = InvoiceService.create_from_delivery_note(
        delivery_note=delivery_note, user=user
    )
    invoice.items.update(note=notes)
    invoice.crate_items.update(note=notes)
    InvoiceService.finalize_invoice(invoice, user=user)

    for document in (order, delivery_note, invoice):
        document.refresh_from_db()
    return Documents(order, delivery_note, invoice)


def _raw_update(row: models.Model, **columns) -> None:
    """UPDATE past both Python layers, in a savepoint so a refusal leaves the
    test's transaction usable."""
    set_clause = ", ".join(f"{column} = %s" for column in columns)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            f"UPDATE {row._meta.db_table} SET {set_clause} WHERE id = %s",
            [*columns.values(), row.pk],
        )


# ---------------------------------------------------------------------------
# user.delete()
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDeletingAUserKeepsTheRows:
    def test_share_import_keeps_its_amounts(self, tenant):
        user = JasminUserFactory()
        batch = ShareImportBatch.objects.create(
            file_checksum="a" * 64,
            year=2026,
            delivery_week=15,
            status=ShareImportBatch.STATUS_APPLIED,
            applied_at=timezone.now(),
            applied_by=user,
            created_by=user,
        )
        demand = ExternalShareDemand.objects.create(
            batch=batch,
            year=2026,
            delivery_week=15,
            delivery_station_day=DeliveryStationDayFactory(),
            share_type_variation=ShareTypeVariationFactory(),
            quantity=7,
        )
        applied_at = batch.applied_at

        user.delete()
        connection.check_constraints()

        batch.refresh_from_db()
        assert batch.created_by_id is None
        assert batch.applied_by_id is None
        assert batch.status == ShareImportBatch.STATUS_APPLIED
        assert batch.applied_at == applied_at
        demand.refresh_from_db()
        assert demand.batch_id == batch.pk
        assert demand.quantity == 7

    @pytest.mark.parametrize(
        "factory", [MemberFactory, CoopShareFactory, SubscriptionFactory]
    )
    def test_cancelled_row_stays_cancelled(self, tenant, factory):
        user = JasminUserFactory()
        row = factory()
        cancelled_at = timezone.now()
        type(row).objects.filter(pk=row.pk).update(
            cancelled_by=user, cancelled_at=cancelled_at, cancellation_reason="moved"
        )

        user.delete()
        connection.check_constraints()

        row = type(row).objects.get(pk=row.pk)
        assert row.cancelled_by_id is None
        assert row.cancelled_at == cancelled_at
        assert row.cancellation_reason == "moved"

    @pytest.mark.parametrize("factory", [HarvestFactory, ShareContentFactory])
    def test_documentation_row_stays_finalized(self, tenant, factory):
        user = JasminUserFactory()
        row = factory(created_by=user)
        row.finalize(user=user)

        user.delete()
        connection.check_constraints()

        stored = type(row).objects.get(pk=row.pk)
        assert stored.created_by_id is None
        assert stored.finalized_by_id is None
        assert stored.is_finalized is True
        assert stored.finalized_at == row.finalized_at

    def test_finalized_documents_stay_sealed(self, tenant):
        user = JasminUserFactory()
        documents = _finalized_documents(user)
        storno = InvoiceService.create_storno(
            documents.invoice, reason="wrong amount", user=user
        )
        storno.refresh_from_db()
        rows = [*documents.rows(), *_invoice_rows(storno)]
        assert len(rows) == 12
        for row in rows:
            assert row.finalized_by_id == user.pk, row._meta.label
            assert getattr(row, "created_by_id", user.pk) == user.pk, row._meta.label

        user.delete()
        connection.check_constraints()

        for row in rows:
            stored = type(row).objects.get(pk=row.pk)
            assert stored.finalized_by_id is None, row._meta.label
            assert getattr(stored, "created_by_id", None) is None, row._meta.label
            assert stored.is_finalized is True, row._meta.label
            assert stored.finalized_at == row.finalized_at, row._meta.label
        for invoice in (documents.invoice, storno):
            stored = InvoiceReseller.objects.get(pk=invoice.pk)
            assert stored.document_hash
            assert stored.document_hash == invoice.document_hash
        drifted = {record["id"] for record in find_drifted_invoices()}
        assert not drifted & {documents.invoice.pk, storno.pk}

    def test_finalized_offer_stays_finalized(self, tenant):
        user = JasminUserFactory()
        offer = OfferFactory()
        offer.finalize(user=user)

        user.delete()
        connection.check_constraints()

        offer.refresh_from_db()
        assert offer.finalized_by_id is None
        assert offer.is_finalized is True

    def test_somebody_elses_documents_keep_their_name(self, tenant):
        leaving, staying = JasminUserFactory(), JasminUserFactory()
        _finalized_documents(leaving)
        kept = _finalized_documents(staying, week=16)

        leaving.delete()

        for row in kept.rows():
            stored = type(row).objects.get(pk=row.pk)
            assert stored.finalized_by_id == staying.pk, row._meta.label


# ---------------------------------------------------------------------------
# The trigger: only to NULL, and only those two columns
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestTriggerOnlyReleasesTheUser:
    def test_both_columns_can_be_cleared(self, tenant):
        invoice = _finalized_documents(JasminUserFactory()).invoice

        _raw_update(invoice, finalized_by_id=None, created_by_id=None)

        invoice.refresh_from_db()
        assert invoice.finalized_by_id is None
        assert invoice.created_by_id is None

    @pytest.mark.parametrize("column", ["created_by_id", "finalized_by_id"])
    def test_a_document_cannot_be_given_to_somebody_else(self, tenant, column):
        invoice = _finalized_documents(JasminUserFactory()).invoice

        with pytest.raises(IntegrityError, match=column):
            _raw_update(invoice, **{column: JasminUserFactory().pk})

    def test_line_and_offer_cannot_be_given_to_somebody_else(self, tenant):
        line = _finalized_documents(JasminUserFactory()).invoice.items.get()
        offer = OfferFactory()
        offer.finalize(user=JasminUserFactory())

        for row in (line, offer):
            with pytest.raises(IntegrityError, match="finalized_by_id"):
                _raw_update(row, finalized_by_id=JasminUserFactory().pk)

    def test_an_empty_column_cannot_be_filled(self, tenant):
        invoice = _finalized_documents(None).invoice
        assert invoice.finalized_by_id is None

        for column in ("created_by_id", "finalized_by_id"):
            with pytest.raises(IntegrityError, match=column):
                _raw_update(invoice, **{column: JasminUserFactory().pk})

    def test_no_other_column_changes_along_with_the_clearing(self, tenant):
        user = JasminUserFactory()
        line = _finalized_documents(user).invoice.items.get()

        with pytest.raises(IntegrityError, match="price_per_unit"):
            _raw_update(line, finalized_by_id=None, price_per_unit=Decimal("9.99"))

        line.refresh_from_db()
        assert line.finalized_by_id == user.pk
        assert line.price_per_unit == Decimal("3.00")


# ---------------------------------------------------------------------------
# The Python layer knows no exception
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestPythonLayerStaysStrict:
    def test_save_refuses_to_clear_the_creator(self, tenant):
        invoice = _finalized_documents(JasminUserFactory()).invoice
        invoice.created_by = None

        with pytest.raises(FinalizedError):
            invoice.save(update_fields=["created_by"])

    def test_bulk_update_refuses_to_clear_the_creator(self, tenant):
        order = _finalized_documents(JasminUserFactory()).order

        with pytest.raises(ValidationError, match="bulk-update Order"):
            Order.objects.filter(pk=order.pk).update(created_by=None)


# ---------------------------------------------------------------------------
# The migration and the fields
# ---------------------------------------------------------------------------
def _without_layout(sql: str) -> str:
    return " ".join(sql.split())


class TestReverseRestoresTheEarlierBodies:
    """With ``release_users=False`` the builder writes the bodies the earlier
    migrations installed, so it took over every allowlist, the one-way block
    and the parent-move blocks unchanged."""

    @pytest.mark.parametrize("table", list(_M0055.PROTECTED_TABLES))
    def test_body(self, table):
        if table in _M0024.CONTENT_TABLE_PARENTS:
            earlier = _M0024._function_sql(table, with_parent_move_block=True)
        else:
            spec = _M0002.PROTECTED_TABLES[table]
            earlier = _M0002._build_function_sql(
                table, spec["allowed"], spec["one_way"]
            )
        rebuilt = _M0055._function_sql(table, release_users=False)
        assert _without_layout(rebuilt) == _without_layout(earlier)

    def test_every_protected_table_is_rebuilt(self):
        assert set(_M0055.PROTECTED_TABLES) == set(_M0002.PROTECTED_TABLES)


def test_no_user_reference_blocks_a_deletion():
    """A PROTECT here would only show in a host application, which deletes
    logins; jasmin on its own anonymises them."""
    blocking = [
        f"{relation.related_model.__name__}.{relation.field.name}"
        for relation in get_user_model()._meta.get_fields(include_hidden=True)
        if isinstance(relation, ForeignObjectRel)
        and relation.related_model._meta.app_label in {"commissioning", "tenants"}
        and relation.on_delete in (models.PROTECT, models.RESTRICT)
    ]
    assert blocking == []
