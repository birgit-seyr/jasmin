"""The files of accounting documents are deleted ten years after the end of the
calendar year, for everyone, erased or not; the rows stay.

On the suite's clock, 2026-04-06, that takes documents of 2015 and older.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest import mock

import pytest
import time_machine
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.db import OperationalError
from django.db.models import QuerySet

from apps.commissioning.models import InvoiceReseller, InvoiceResellerContent
from apps.commissioning.services.invoice_hash import find_drifted_invoices
from apps.commissioning.services.invoice_service import InvoiceService
from apps.commissioning.tests.factories import (
    DeliveryNoteResellerFactory,
    InvoiceResellerFactory,
    ResellerFactory,
    ShareArticleFactory,
)
from apps.gdpr.services import GDPRService, expired_files
from apps.gdpr.services.expired_files import delete_expired_files
from apps.gdpr.services.subjects import ErasureSubject
from apps.gdpr.tasks import anonymise_long_cancelled_members
from apps.payments.constants import PaymentMethodOptions
from apps.payments.models import BillingRun, BillingRunStatus
from apps.shared.tenants.models import Tenant

LAST_EXPIRED_DAY = datetime.date(2015, 12, 31)
FIRST_KEPT_DAY = datetime.date(2016, 1, 1)


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()
    yield
    cache.clear()


def _billing_run(collection_date: datetime.date) -> BillingRun:
    return BillingRun.objects.create(
        period_start=collection_date.replace(day=1),
        period_end=collection_date,
        collection_date=collection_date,
        payment_method=PaymentMethodOptions.SEPA_DIRECT_DEBIT,
        status=BillingRunStatus.EXPORTED,
        total_amount=Decimal("25.00"),
        charge_count=1,
        sepa_xml_export=ContentFile(b"<Document/>", name="run.xml"),
    )


def _invoice(date: datetime.date, **fields) -> InvoiceReseller:
    return InvoiceResellerFactory(
        date=date,
        file=ContentFile(b"%PDF name+address", name="invoice.pdf"),
        xml_file=ContentFile(b"<zugferd/>", name="invoice.xml"),
        **fields,
    )


def _delivery_note(date: datetime.date):
    return DeliveryNoteResellerFactory(
        date=date, file=ContentFile(b"%PDF name+address", name="note.pdf")
    )


def _finalize(document, finalized_at: datetime.datetime) -> None:
    type(document).objects.filter(pk=document.pk).update(
        is_finalized=True, finalized_at=finalized_at
    )


def _files(row) -> list:
    """The row's files as they are stored now, without the empty columns."""
    stored = type(row).objects.get(pk=row.pk)
    return [
        getattr(stored, name)
        for name in ("sepa_xml_export", "file", "xml_file")
        if getattr(stored, name, None)
    ]


def _is_on_disk(stored_file) -> bool:
    return stored_file.storage.exists(stored_file.name)


def _deletion_fails_for(file_name: str):
    """The storage refuses to delete this one file and deletes any other."""
    delete = FileSystemStorage.delete

    def delete_or_fail(storage, name):
        if name == file_name:
            raise OSError("storage down")
        return delete(storage, name)

    return mock.patch.object(
        FileSystemStorage, "delete", autospec=True, side_effect=delete_or_fail
    )


@pytest.mark.django_db
class TestWhichFilesGo:
    @pytest.mark.parametrize(
        ("make", "file_count"),
        [(_billing_run, 1), (_invoice, 2), (_delivery_note, 1)],
        ids=["billing-run", "invoice", "delivery-note"],
    )
    def test_the_retention_ends_with_the_tenth_calendar_year(
        self, tenant, make, file_count
    ):
        expired, kept = make(LAST_EXPIRED_DAY), make(FIRST_KEPT_DAY)
        expired_files_before, kept_files = _files(expired), _files(kept)
        assert len(expired_files_before) == file_count
        assert all(_is_on_disk(stored) for stored in expired_files_before)

        assert delete_expired_files(tenant) == file_count

        # The row is still there, only without its files.
        assert _files(expired) == []
        assert not any(_is_on_disk(stored) for stored in expired_files_before)
        assert _files(kept) == kept_files
        assert all(_is_on_disk(stored) for stored in kept_files)
        assert delete_expired_files(tenant) == 0

    def test_a_finalized_invoice_loses_only_its_files_and_still_verifies(self, tenant):
        invoice = _invoice(LAST_EXPIRED_DAY)
        InvoiceResellerContent.objects.create(
            invoice=invoice,
            share_article=ShareArticleFactory(),
            amount=Decimal("10.000"),
            price_per_unit=Decimal("1.00"),
            unit="KG",
            size="M",
            tax_rate=Decimal("7.00"),
        )
        with time_machine.travel(datetime.datetime(2015, 12, 31, 12, 0)):
            InvoiceService.finalize_invoice(invoice, skip_quota=True)
        before = InvoiceReseller.objects.values().get(pk=invoice.pk)
        assert before["is_finalized"] is True
        assert before["document_hash"]

        assert delete_expired_files(tenant) == 2

        after = InvoiceReseller.objects.values().get(pk=invoice.pk)
        assert after == {**before, "file": "", "xml_file": ""}
        drifted = {record["id"] for record in find_drifted_invoices()}
        assert invoice.pk not in drifted

    def test_a_finalized_delivery_note_loses_its_file(self, tenant):
        note = _delivery_note(LAST_EXPIRED_DAY)
        _finalize(note, datetime.datetime(2015, 12, 31, 12, tzinfo=datetime.UTC))

        assert delete_expired_files(tenant) == 1
        assert _files(note) == []

    @pytest.mark.parametrize(
        "make", [_invoice, _delivery_note], ids=["invoice", "delivery-note"]
    )
    def test_a_document_finalized_this_year_keeps_its_files(self, tenant, make):
        document = make(LAST_EXPIRED_DAY)
        _finalize(document, datetime.datetime(2026, 3, 2, 12, tzinfo=datetime.UTC))
        files = _files(document)

        assert delete_expired_files(tenant) == 0
        assert _files(document) == files
        assert all(_is_on_disk(stored) for stored in files)

    @pytest.mark.parametrize(
        "make", [_invoice, _delivery_note], ids=["invoice", "delivery-note"]
    )
    def test_a_document_without_a_date_keeps_its_files(self, tenant, make):
        document = make(LAST_EXPIRED_DAY)
        type(document).objects.filter(pk=document.pk).update(date=None)
        files = _files(document)

        assert delete_expired_files(tenant) == 0
        assert _files(document) == files
        assert all(_is_on_disk(stored) for stored in files)

    def test_an_invoice_still_owed_loses_its_files_too(self, tenant):
        invoice = _invoice(LAST_EXPIRED_DAY, has_been_paid=False)
        _finalize(invoice, datetime.datetime(2015, 12, 31, 12, tzinfo=datetime.UTC))
        subject = ErasureSubject.of_reseller(invoice.reseller)
        assert GDPRService.check_retention_blocks_for_subject(subject)

        assert delete_expired_files(tenant) == 2
        assert _files(invoice) == []

    def test_an_erased_resellers_files_follow_the_same_rule(self, tenant):
        """Ten years to the day are over in February 2026, the tenth calendar
        year only at the end of it."""
        reseller = ResellerFactory(linked_user=None)
        invoice = _invoice(datetime.date(2016, 2, 1), reseller=reseller)
        GDPRService.anonymize_subject(ErasureSubject.of_reseller(reseller))

        assert delete_expired_files(tenant) == 0
        assert len(_files(invoice)) == 2

        with time_machine.travel(datetime.datetime(2027, 1, 1, 12, 0)):
            assert delete_expired_files(tenant) == 2
        assert _files(invoice) == []


@pytest.mark.django_db
class TestWhenADeletionFails:
    def test_the_others_go_and_the_operator_hears_of_it_once(
        self, tenant, mailoutbox, django_capture_on_commit_callbacks
    ):
        broken, other_run = (_billing_run(LAST_EXPIRED_DAY) for _ in range(2))
        invoice = _invoice(LAST_EXPIRED_DAY)
        [stored] = _files(broken)

        with _deletion_fails_for(stored.name):
            with django_capture_on_commit_callbacks(execute=True):
                assert delete_expired_files(tenant) == 3
            with django_capture_on_commit_callbacks(execute=True):
                assert delete_expired_files(tenant) == 0

        assert _files(other_run) == _files(invoice) == []
        assert _files(broken) == [stored]
        assert _is_on_disk(stored)
        [mail] = mailoutbox
        assert "files of 1 old document(s) not deleted" in mail.subject
        assert f"billingrun {broken.pk}" in mail.body

        assert delete_expired_files(tenant) == 1
        assert _files(broken) == []
        assert not _is_on_disk(stored)

    def test_an_invoice_whose_xml_fails_loses_its_pdf(self, tenant):
        invoice = _invoice(LAST_EXPIRED_DAY)
        pdf, xml = _files(invoice)

        with _deletion_fails_for(xml.name):
            assert delete_expired_files(tenant) == 1

        assert _files(invoice) == [xml]
        assert not _is_on_disk(pdf)
        assert _is_on_disk(xml)

        assert delete_expired_files(tenant) == 1
        assert _files(invoice) == []
        assert not _is_on_disk(xml)

    def test_a_row_that_can_not_be_updated_keeps_its_file(self, tenant):
        run = _billing_run(LAST_EXPIRED_DAY)
        [stored] = _files(run)

        with mock.patch.object(QuerySet, "update", side_effect=OperationalError):
            assert delete_expired_files(tenant) == 0

        assert _files(run) == [stored]
        assert _is_on_disk(stored)

    def test_a_file_that_is_not_found_stays_named_on_its_row(self, tenant):
        """The media folder may only be unavailable; the row is the one place
        that says which file is still to be deleted."""
        invoice = _invoice(LAST_EXPIRED_DAY)
        pdf, _xml = _files(invoice)
        pdf.storage.delete(pdf.name)

        with mock.patch.object(expired_files.log, "warning") as warning:
            assert delete_expired_files(tenant) == 1

        [call] = warning.call_args_list
        assert call.args[0].startswith("gdpr.expired_file_missing")
        assert call.args[1:] == (f"invoicereseller {invoice.pk}", "file", pdf.name)
        assert _files(invoice) == [pdf]


@pytest.mark.django_db
class TestTheNightlySweep:
    def test_it_deletes_them_for_a_deactivated_tenant_too(self, tenant):
        run = _billing_run(LAST_EXPIRED_DAY)
        [stored] = _files(run)
        Tenant.objects.filter(pk=tenant.pk).update(is_active=False)

        result = anonymise_long_cancelled_members.call_local()

        assert result["files_deleted"] == 1
        assert _files(run) == []
        assert not _is_on_disk(stored)
