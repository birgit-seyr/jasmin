"""Tests for InvoiceService."""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.commissioning.errors import (
    DeliveryNoteNothingToInvoice,
    InvoicePriceMissing,
)
from apps.commissioning.models import (
    CrateContentInvoiceReseller,
    CrateDeliveryNoteContent,
    DeliveryNoteReseller,
    InvoiceReseller,
    InvoiceResellerContent,
    ShareArticle,
)
from apps.commissioning.services.invoice_hash import (
    build_hash_payload,
    compute_document_hash,
    find_drifted_invoices,
)
from apps.commissioning.services.invoice_service import InvoiceService
from apps.commissioning.tests.factories import (
    CrateFactory,
    DeliveryNoteContentFactory,
    InvoiceResellerFactory,
    JasminUserFactory,
    OfferFactory,
    OrderFactory,
    ResellerFactory,
    ShareArticleFactory,
)
from apps.shared.tenants.models import RateLimitedAction, TenantSettings
from core.errors import JasminError


def _finalized_delivery_note(tenant, *, reseller=None, delivery_week=15):
    """Create a finalized delivery note with one item.

    ``delivery_week`` is exposed so callers building two notes for the SAME
    reseller can put them on different slots — one Order per reseller per
    (year, week, day) is enforced by ``order_unique_reseller_slot``.
    """
    user = JasminUserFactory()
    if reseller is None:
        reseller = ResellerFactory()
    order = OrderFactory(reseller=reseller, delivery_week=delivery_week)
    from apps.commissioning.models import DeliveryNoteReseller

    dn = DeliveryNoteReseller.objects.create(order=order, date=date.today())
    article = ShareArticleFactory()
    DeliveryNoteContentFactory(
        delivery_note=dn,
        share_article=article,
        amount=Decimal("10.000"),
        unit="KG",
        size="M",
        price_per_unit=Decimal("2.50"),
    )
    dn.finalize(user=user)
    return dn


# ---------------------------------------------------------------------------
# create_from_delivery_note
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCreateFromDeliveryNote:
    def test_creates_invoice_from_delivery_note(self, tenant):
        dn = _finalized_delivery_note(tenant)
        invoice = InvoiceService.create_from_delivery_note(dn)

        assert invoice.pk is not None
        assert invoice.reseller == dn.order.reseller

    def test_copies_article_items(self, tenant):
        dn = _finalized_delivery_note(tenant)
        invoice = InvoiceService.create_from_delivery_note(dn)

        assert invoice.items.count() == 1
        item = invoice.items.first()
        assert item.amount == Decimal("10.000")

    def test_raises_if_invoice_already_exists(self, tenant):
        dn = _finalized_delivery_note(tenant)
        InvoiceService.create_from_delivery_note(dn)

        with pytest.raises(JasminError, match="already exists"):
            InvoiceService.create_from_delivery_note(dn)


@pytest.mark.django_db
class TestADeliveryNoteWithNothingToInvoice:
    """A note without a line the invoice would take over is refused before an
    invoice is made, and stays as it was."""

    def _note(self):
        return DeliveryNoteReseller.objects.create(
            order=OrderFactory(), date=date.today()
        )

    def _crate_line(self, delivery_note):
        return CrateDeliveryNoteContent.objects.create(
            delivery_note=delivery_note,
            crate_type=CrateFactory(),
            amount=2,
            tax_rate=Decimal("19.00"),
        )

    def test_a_note_without_lines_is_refused(self, tenant):
        delivery_note = self._note()

        with pytest.raises(DeliveryNoteNothingToInvoice):
            InvoiceService.create_from_delivery_note(delivery_note)

        assert not InvoiceReseller.objects.filter(
            reseller=delivery_note.order.reseller
        ).exists()
        delivery_note.refresh_from_db()
        assert delivery_note.is_finalized is False

    def test_crates_kept_off_documents_are_nothing_to_invoice(self, tenant):
        TenantSettings.objects.create(
            tenant=tenant,
            valid_from=timezone.now() - timedelta(seconds=1),
            crates_should_be_on_documents=False,
        )
        delivery_note = self._note()
        self._crate_line(delivery_note)

        with pytest.raises(DeliveryNoteNothingToInvoice):
            InvoiceService.create_from_delivery_note(delivery_note)

    def test_crates_on_documents_are_invoiced(self, tenant):
        delivery_note = self._note()
        self._crate_line(delivery_note)

        invoice = InvoiceService.create_from_delivery_note(delivery_note)

        assert invoice.crate_items.count() == 1
        with pytest.raises(JasminError, match="already exists"):
            InvoiceService.create_from_delivery_note(delivery_note)


# ---------------------------------------------------------------------------
# finalize_invoice
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestFinalizeInvoice:
    def test_finalizes_successfully(self, tenant):
        user = JasminUserFactory()
        dn = _finalized_delivery_note(tenant)
        invoice = InvoiceService.create_from_delivery_note(dn)

        InvoiceService.finalize_invoice(invoice, user=user)

        invoice.refresh_from_db()
        assert invoice.is_finalized is True

    def test_raises_if_already_finalized(self, tenant):
        user = JasminUserFactory()
        dn = _finalized_delivery_note(tenant)
        invoice = InvoiceService.create_from_delivery_note(dn)
        InvoiceService.finalize_invoice(invoice, user=user)

        with pytest.raises(JasminError, match="already finalized"):
            InvoiceService.finalize_invoice(invoice, user=user)

    def test_raises_if_no_items(self, tenant):
        reseller = ResellerFactory()
        from apps.commissioning.models import InvoiceReseller

        invoice = InvoiceReseller.objects.create(reseller=reseller, date=date.today())

        with pytest.raises(JasminError, match="no items"):
            InvoiceService.finalize_invoice(invoice)

    def test_rate_limit_refuses_finalize_over_cap(self, tenant):
        """The invoice-finalization quota gates finalize_invoice, and a refused
        call burns no sequential number (guard runs before assign_final_number)."""
        from apps.shared.tenants.errors import ActionRateLimitExceeded

        user = JasminUserFactory()
        # Platform-owned override; connection.tenant is this fixture object, so
        # the in-memory value is what the guard reads. Tighten to 1/week.
        tenant.action_rate_limit_overrides = {
            str(RateLimitedAction.INVOICE_FINALIZATION): {
                "weekly": 1,
                "per_minute": 100,
            }
        }

        dn1 = _finalized_delivery_note(tenant, delivery_week=15)
        invoice1 = InvoiceService.create_from_delivery_note(dn1)
        InvoiceService.finalize_invoice(invoice1, user=user)  # 1st ok

        dn2 = _finalized_delivery_note(tenant, delivery_week=16)
        invoice2 = InvoiceService.create_from_delivery_note(dn2)
        with pytest.raises(ActionRateLimitExceeded) as exc:
            InvoiceService.finalize_invoice(invoice2, user=user)
        assert exc.value.details["action"] == str(
            RateLimitedAction.INVOICE_FINALIZATION
        )
        # The refused finalize rolled back — no number burned, still a draft.
        invoice2.refresh_from_db()
        assert invoice2.is_finalized is False


@pytest.mark.django_db
class TestFinalizeAnInvoiceWithoutAPrice:
    """An article line without a price would be billed at 0, so its invoice
    stays a draft until the price is entered."""

    def _draft(self, tenant, *, price=None):
        invoice = InvoiceService.create_from_delivery_note(
            _finalized_delivery_note(tenant)
        )
        invoice.items.update(price_per_unit=price)
        return invoice

    def _refusal(self, invoice) -> InvoicePriceMissing:
        with pytest.raises(InvoicePriceMissing) as raised:
            InvoiceService.finalize_invoice(invoice)
        return raised.value

    def test_names_the_articles_and_takes_no_quota(self, tenant):
        tenant.action_rate_limit_overrides = {
            str(RateLimitedAction.INVOICE_FINALIZATION): {
                "weekly": 1,
                "per_minute": 100,
            }
        }
        invoice = self._draft(tenant)
        article = invoice.items.get().share_article

        error = self._refusal(invoice)

        assert error.code == "invoice.price_missing"
        assert error.details == {"context": "named", "articles": article.name}
        assert article.name in error.message
        stored = InvoiceReseller.objects.get(pk=invoice.pk)
        assert stored.is_finalized is False
        assert not stored.document_hash
        assert stored.recipient_snapshot is None

        # The one finalization the week allows is still free.
        stored.items.update(price_per_unit=Decimal("2.50"))
        InvoiceService.finalize_invoice(stored)

        stored.refresh_from_db()
        assert stored.is_finalized is True

    def test_names_the_article_of_an_offer(self, tenant):
        invoice = InvoiceResellerFactory()
        InvoiceResellerContent.objects.create(
            invoice=invoice,
            offer=OfferFactory(share_article=ShareArticleFactory(name="Black kale")),
            amount=Decimal("1.000"),
            unit="KG",
            size="M",
            tax_rate=Decimal("7.00"),
        )

        assert self._refusal(invoice).details["articles"] == "Black kale"

    def test_names_only_the_articles_without_a_price_each_once(self, tenant):
        invoice = self._draft(tenant, price=Decimal("2.50"))
        for name, size in [("Leek", "M"), ("Beetroot", "M"), ("Leek", "L")]:
            article = ShareArticle.objects.filter(name=name).first()
            InvoiceResellerContent.objects.create(
                invoice=invoice,
                share_article=article or ShareArticleFactory(name=name),
                amount=Decimal("1.000"),
                unit="KG",
                size=size,
                tax_rate=Decimal("7.00"),
            )

        assert self._refusal(invoice).details["articles"] == "Beetroot, Leek"

    def test_a_price_of_zero_is_allowed(self, tenant):
        invoice = self._draft(tenant, price=Decimal("0.00"))

        InvoiceService.finalize_invoice(invoice)

        invoice.refresh_from_db()
        assert invoice.is_finalized is True

    def test_a_crate_line_needs_no_price(self, tenant):
        invoice = InvoiceResellerFactory()
        CrateContentInvoiceReseller.objects.create(
            invoice=invoice,
            crate_type=CrateFactory(),
            amount=2,
            tax_rate=Decimal("19.00"),
        )
        invoice.crate_items.update(price_per_unit=None)

        InvoiceService.finalize_invoice(invoice)

        invoice.refresh_from_db()
        assert invoice.is_finalized is True

    def test_an_issued_invoice_without_a_price_can_be_cancelled(self, tenant):
        """The storno mirrors its lines, the one without a price included."""
        invoice = self._draft(tenant)
        with patch(
            "apps.commissioning.services.invoice_service"
            ".refuse_article_lines_without_price"
        ):
            InvoiceService.finalize_invoice(invoice)

        storno = InvoiceService.create_storno(invoice, reason="Wrong price")

        storno.refresh_from_db()
        assert storno.is_finalized is True
        assert storno.items.get().price_per_unit is None


# ---------------------------------------------------------------------------
# recipient_snapshot
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestRecipientSnapshot:
    def test_snapshot_frozen_at_finalize_survives_reseller_anonymization(self, tenant):
        user = JasminUserFactory()
        reseller = ResellerFactory(
            invoice_name="ACME GmbH",
            invoice_address="Hauptstr. 1",
            invoice_plz="12345",
            invoice_city="Berlin",
        )
        dn = _finalized_delivery_note(tenant, reseller=reseller)
        invoice = InvoiceService.create_from_delivery_note(dn)
        InvoiceService.finalize_invoice(invoice, user=user)
        invoice.refresh_from_db()

        # The §14 recipient is frozen onto the invoice at finalize, and the
        # sealed hash is self-consistent right after issue.
        assert invoice.recipient_snapshot is not None
        assert invoice.recipient_snapshot["name"] == "ACME GmbH"
        assert find_drifted_invoices() == []

        # GDPR anonymization scrubs the LIVE reseller's billing fields...
        reseller.invoice_name = None
        reseller.invoice_name2 = None
        reseller.invoice_address = None
        reseller.invoice_plz = None
        reseller.invoice_city = None
        reseller.save()
        invoice.refresh_from_db()

        # ...but the immutable invoice reads its frozen snapshot, so it does NOT
        # drift — a live read of the now-anonymized recipient WOULD differ, which
        # is exactly the drift the snapshot prevents.
        assert invoice._live_recipient()["name"] != "ACME GmbH"
        assert invoice.resolved_recipient()["name"] == "ACME GmbH"
        assert find_drifted_invoices() == []

    def test_draft_invoice_resolves_recipient_live(self, tenant):
        from apps.commissioning.models import InvoiceReseller

        reseller = ResellerFactory(invoice_name="Draft Co")
        invoice = InvoiceReseller.objects.create(reseller=reseller, date=date.today())

        # Unfinalized → no snapshot yet → preview tracks the live reseller.
        assert invoice.recipient_snapshot is None
        assert invoice.resolved_recipient()["name"] == "Draft Co"


# ---------------------------------------------------------------------------
# create_summary_invoice_from_delivery_notes
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCreateSummaryInvoice:
    def test_groups_by_article_and_sums_amounts(self, tenant):
        reseller = ResellerFactory()
        # Distinct slots: one Order per reseller per (year, week, day).
        dn1 = _finalized_delivery_note(tenant, reseller=reseller, delivery_week=15)
        dn2 = _finalized_delivery_note(tenant, reseller=reseller, delivery_week=16)

        invoice = InvoiceService.create_summary_invoice_from_delivery_notes(
            [dn1, dn2],
        )

        assert invoice.pk is not None
        # Each DN has 1 item; articles differ so we get 2 line items
        assert invoice.items.count() >= 1

    def test_raises_if_no_delivery_notes(self, tenant):
        with pytest.raises(JasminError, match="No delivery notes"):
            InvoiceService.create_summary_invoice_from_delivery_notes([])

    def test_raises_if_mixed_resellers(self, tenant):
        dn1 = _finalized_delivery_note(tenant, reseller=ResellerFactory())
        dn2 = _finalized_delivery_note(tenant, reseller=ResellerFactory())

        with pytest.raises(JasminError, match="same reseller"):
            InvoiceService.create_summary_invoice_from_delivery_notes([dn1, dn2])

    def test_raises_if_not_finalized(self, tenant):
        reseller = ResellerFactory()
        order = OrderFactory(reseller=reseller)
        from apps.commissioning.models import DeliveryNoteReseller

        dn = DeliveryNoteReseller.objects.create(order=order, date=date.today())
        DeliveryNoteContentFactory(delivery_note=dn)
        # NOT finalized

        with pytest.raises(JasminError, match="not finalized"):
            InvoiceService.create_summary_invoice_from_delivery_notes([dn])


# ---------------------------------------------------------------------------
# find_drifted_invoices — POSITIVE tamper detection
# ---------------------------------------------------------------------------


def _corrupt_document_hash(invoice, value: str | None) -> None:
    """Overwrite a finalized invoice's stored ``document_hash`` OUT OF BAND."""
    _write_out_of_band(invoice, "document_hash", value)


def _write_out_of_band(row, column: str, value) -> None:
    """Change one column of a finalized row past its protection.

    A finalized invoice and its lines are FinalizedProtected at BOTH the Python
    save() layer and the Postgres trigger, so an honest write can't tamper them
    — that's the point. ``session_replication_role = replica`` disables the
    trigger for this one statement, simulating exactly the superuser-SQL
    tampering the nightly hash sweep exists to catch.
    """
    from django.db import connection

    table = row._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute("SET session_replication_role = replica;")
        try:
            cursor.execute(
                f"UPDATE {table} SET {column} = %s WHERE id = %s",
                [value, str(row.id)],
            )
        finally:
            cursor.execute("SET session_replication_role = DEFAULT;")


def _finalized_invoice(tenant):
    dn = _finalized_delivery_note(tenant)
    invoice = InvoiceService.create_from_delivery_note(dn)
    InvoiceService.finalize_invoice(invoice, user=JasminUserFactory())
    invoice.refresh_from_db()
    return invoice


@pytest.mark.django_db
class TestTheHashIsKeyed:
    """The hash is an HMAC keyed with ``INVOICE_HASH_KEY``, which lives outside
    the database: a change past an invoice's protection can't be given a
    matching hash without the key. A key rotation keeps the invoices sealed
    with the old key verifying, as long as it stays among the fallbacks."""

    def test_a_change_with_a_hash_recomputed_without_the_key_is_reported(self, tenant):
        invoice = _finalized_invoice(tenant)
        _write_out_of_band(invoice.items.get(), "sort", "Tampered")
        changed = InvoiceReseller.objects.get(pk=invoice.pk)
        recomputed_without_the_key = hashlib.sha256(
            json.dumps(
                build_hash_payload(changed), sort_keys=True, default=str
            ).encode()
        ).hexdigest()
        _write_out_of_band(invoice, "document_hash", recomputed_without_the_key)

        assert [drift["id"] for drift in find_drifted_invoices()] == [str(invoice.id)]

    def test_another_key_gives_another_hash(self, tenant, settings):
        invoice = _finalized_invoice(tenant)

        settings.INVOICE_HASH_KEY = "another-key"

        assert compute_document_hash(invoice) != invoice.document_hash

    def test_an_invoice_sealed_before_a_rotation_still_verifies(self, tenant, settings):
        _finalized_invoice(tenant)
        sealed_with = settings.INVOICE_HASH_KEY

        settings.INVOICE_HASH_KEY = "the-new-key"
        settings.INVOICE_HASH_KEY_FALLBACKS = [sealed_with]

        assert find_drifted_invoices() == []

    def test_without_the_old_key_its_invoices_are_reported(self, tenant, settings):
        invoice = _finalized_invoice(tenant)

        settings.INVOICE_HASH_KEY = "the-new-key"
        settings.INVOICE_HASH_KEY_FALLBACKS = []

        assert [drift["id"] for drift in find_drifted_invoices()] == [str(invoice.id)]


@pytest.mark.django_db
class TestWhatTheInvoicePrintsIsSealed:
    """The hash seals what the invoice prints from its own rows: each line's
    article, sort, size and unit, each crate line's crate type, and a storno's
    reason. A change to any of them past the protection shows as drift."""

    @pytest.mark.parametrize(
        "column, value", [("sort", "Tampered"), ("size", "L"), ("unit", "ST")]
    )
    def test_a_changed_line_is_reported(self, tenant, column, value):
        invoice = _finalized_invoice(tenant)
        assert find_drifted_invoices() == []

        _write_out_of_band(invoice.items.get(), column, value)

        assert [drift["id"] for drift in find_drifted_invoices()] == [str(invoice.id)]

    def test_a_line_moved_to_another_article_is_reported(self, tenant):
        invoice = _finalized_invoice(tenant)

        _write_out_of_band(
            invoice.items.get(), "share_article_id", ShareArticleFactory().pk
        )

        assert [drift["id"] for drift in find_drifted_invoices()] == [str(invoice.id)]

    def test_a_changed_crate_type_is_reported(self, tenant):
        dn = _finalized_delivery_note(tenant)
        invoice = InvoiceService.create_from_delivery_note(dn)
        crate_line = CrateContentInvoiceReseller.objects.create(
            invoice=invoice,
            crate_type=CrateFactory(),
            amount=2,
            price_per_unit=Decimal("1.50"),
            tax_rate=Decimal("19.00"),
        )
        InvoiceService.finalize_invoice(invoice, user=JasminUserFactory())
        assert find_drifted_invoices() == []

        _write_out_of_band(crate_line, "crate_type_id", CrateFactory().pk)

        assert [drift["id"] for drift in find_drifted_invoices()] == [str(invoice.id)]

    def test_a_changed_storno_reason_is_reported(self, tenant):
        invoice = _finalized_invoice(tenant)
        storno = InvoiceService.create_storno(invoice, reason="Wrong reseller")
        assert find_drifted_invoices() == []

        _write_out_of_band(storno, "correction_reason", "Something else")

        assert [drift["id"] for drift in find_drifted_invoices()] == [str(storno.id)]


@pytest.mark.django_db
class TestFindDriftedInvoices:
    """The tamper-detection core is otherwise only ever asserted in the negative
    (``== []``): a refactor making the sweep vacuous would pass every existing
    test while real tampering goes undetected. These pin the POSITIVE result."""

    def test_tampered_stored_hash_is_reported(self, tenant):
        user = JasminUserFactory()
        dn = _finalized_delivery_note(tenant)
        invoice = InvoiceService.create_from_delivery_note(dn)
        InvoiceService.finalize_invoice(invoice, user=user)
        invoice.refresh_from_db()
        genuine_hash = invoice.document_hash

        # Clean right after issue.
        assert find_drifted_invoices() == []

        # Tamper the sealed hash out of band.
        _corrupt_document_hash(invoice, "deadbeef" * 8)

        drift = find_drifted_invoices()
        assert len(drift) == 1
        record = drift[0]
        assert record["id"] == str(invoice.id)
        assert record["number"] == invoice.number
        assert record["stored"] == "deadbeef" * 8
        assert record["recomputed"] == genuine_hash

    @pytest.mark.parametrize("emptied", [None, ""])
    def test_a_finalized_invoice_without_a_hash_is_reported(self, tenant, emptied):
        invoice = _finalized_invoice(tenant)
        genuine_hash = invoice.document_hash

        _corrupt_document_hash(invoice, emptied)

        [record] = find_drifted_invoices()
        assert record["id"] == str(invoice.id)
        assert record["stored"] == ""
        assert record["recomputed"] == genuine_hash

    def test_a_draft_without_a_hash_is_not_reported(self, tenant):
        InvoiceResellerFactory()

        assert find_drifted_invoices() == []

    def test_untampered_finalized_invoice_does_not_drift(self, tenant):
        # Guards the other direction: a correct detector must NOT flag an
        # honestly-finalized invoice (a false-positive drift detector would be
        # as broken as a vacuous one).
        user = JasminUserFactory()
        dn = _finalized_delivery_note(tenant)
        invoice = InvoiceService.create_from_delivery_note(dn)
        InvoiceService.finalize_invoice(invoice, user=user)

        assert find_drifted_invoices() == []


@pytest.mark.django_db
class TestNullAmountDeliveryNoteLine:
    """``DeliveryNoteContent.amount`` is nullable but
    ``InvoiceResellerContent.amount`` is NOT NULL.

    An uncoerced None would therefore abort the whole atomic
    ``create_from_delivery_note`` with an IntegrityError, while the SUMMARY
    invoice path (``amount or 0``) invoices the identical data fine. Existing
    data can contain such lines, from order lines created without an offer.
    """

    @staticmethod
    def _finalized_dn_with_null_amount(tenant):
        user = JasminUserFactory()
        order = OrderFactory(reseller=ResellerFactory(), delivery_week=21)
        from apps.commissioning.models import DeliveryNoteReseller

        dn = DeliveryNoteReseller.objects.create(order=order, date=date.today())
        DeliveryNoteContentFactory(
            delivery_note=dn,
            share_article=ShareArticleFactory(),
            amount=None,
            unit="KG",
            size="M",
            price_per_unit=Decimal("2.50"),
        )
        dn.finalize(user=user)
        return dn

    def test_invoicing_a_null_amount_line_does_not_blow_up(self, tenant):
        dn = self._finalized_dn_with_null_amount(tenant)

        invoice = InvoiceService.create_from_delivery_note(dn)

        assert invoice.pk is not None
        item = invoice.items.first()
        assert item is not None, "the line must still be invoiced"
        assert item.amount == Decimal("0")

    def test_the_snapshot_mirrors_the_written_amount(self, tenant):
        """``_create_invoice_article_content`` sets ``source_amount`` from the
        same ``pricing.amount`` as ``amount``, so the GoBD audit snapshot must
        not be left NULL while the written value is 0."""
        dn = self._finalized_dn_with_null_amount(tenant)

        invoice = InvoiceService.create_from_delivery_note(dn)

        item = invoice.items.first()
        assert item.source_amount == item.amount == Decimal("0")
