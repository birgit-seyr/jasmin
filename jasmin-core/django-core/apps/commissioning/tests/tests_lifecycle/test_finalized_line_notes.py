"""The note of a finalized document line may become NULL, and nothing else.

The ``*_finalized_protect`` triggers of the six line tables let exactly that
through, for the erasure of a reseller's personal data. The Python layer
(``save()`` / ``QuerySet.update()``) refuses even the clearing.
"""

from __future__ import annotations

import importlib
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from apps.commissioning.models import InvoiceResellerContent
from apps.commissioning.services.invoice_hash import find_drifted_invoices
from apps.commissioning.tests.factories import JasminUserFactory, OfferFactory

from .test_user_deletion import _finalized_documents, _raw_update

_M0055 = importlib.import_module(
    "apps.commissioning.migrations.0055_finalized_rows_release_deleted_users"
)
_M0061 = importlib.import_module(
    "apps.commissioning.migrations.0061_finalized_lines_release_their_notes"
)


def _lines_with_notes():
    """The article and crate lines of a finalized order, delivery note and
    invoice, each with a note written before the documents were finalized."""
    documents = _finalized_documents(JasminUserFactory(), notes="bei Huber abgeben")
    lines = [row for row in documents.rows() if type(row).PARENT_FK_FIELDS]
    assert len(lines) == 6
    assert all(line.is_finalized and line.note for line in lines)
    return documents, lines


@pytest.mark.django_db
class TestTriggerReleasesALineNote:
    def test_every_lines_note_can_be_cleared(self, tenant):
        documents, lines = _lines_with_notes()

        for line in lines:
            type(line)._base_manager.filter(pk=line.pk).update(note=None)

        for line in lines:
            line.refresh_from_db()
            assert line.note is None, line._meta.label
        drifted = {record["id"] for record in find_drifted_invoices()}
        assert documents.invoice.pk not in drifted

    def test_a_note_cannot_be_rewritten(self, tenant):
        _, lines = _lines_with_notes()

        for line in lines:
            with pytest.raises(IntegrityError, match="note"):
                _raw_update(line, note="another text")

    def test_no_other_column_changes_along_with_the_clearing(self, tenant):
        documents, _ = _lines_with_notes()
        line = documents.invoice.items.get()

        with pytest.raises(IntegrityError, match="price_per_unit"):
            _raw_update(line, note=None, price_per_unit=Decimal("9.99"))

        line.refresh_from_db()
        assert line.note == "bei Huber abgeben"
        assert line.price_per_unit == Decimal("3.00")

    def test_an_offers_note_stays(self, tenant):
        offer = OfferFactory(note="nur für Stammkunden")
        offer.finalize(user=JasminUserFactory())

        with pytest.raises(IntegrityError, match="note"):
            _raw_update(offer, note=None)


@pytest.mark.django_db
class TestPythonLayerStaysStrict:
    def test_the_models_own_queryset_refuses_the_clearing(self, tenant):
        documents, _ = _lines_with_notes()
        line = documents.invoice.items.get()

        with pytest.raises(ValidationError, match="bulk-update"):
            InvoiceResellerContent.objects.filter(pk=line.pk).update(note=None)


def _without_layout(sql: str) -> str:
    return " ".join(sql.split())


class TestReverseRestoresTheEarlierBodies:
    """With ``release_line_notes=False`` the builder writes the bodies 0055
    installed, so it took over every allowlist, the one-way block, the
    parent-move blocks and the two user columns unchanged."""

    @pytest.mark.parametrize("table", list(_M0061.PROTECTED_TABLES))
    def test_body(self, table):
        earlier = _M0055._function_sql(table, release_users=True)
        rebuilt = _M0061._function_sql(table, release_line_notes=False)
        assert _without_layout(rebuilt) == _without_layout(earlier)

    def test_every_protected_table_is_rebuilt(self):
        assert _M0061.PROTECTED_TABLES == _M0055.PROTECTED_TABLES
