"""Tests for ``apps.commissioning.services.invoice_reminder``.

The Huey task calls this function without going through HTTP. The
view-level test for ``BulkSendInvoiceRemindersViaEmailView`` only checks
the 202+job contract; the consolidation + SMTP-mocking assertions live
here.

Two contracts pinned down:
  1. ONE consolidated email per reseller, regardless of how many
     ticked invoices belong to that reseller.
  2. ``related_object_type="reseller"`` on the EmailLog row, since
     the single email covers multiple invoices and singling one
     out would be misleading.
"""

from __future__ import annotations

import contextlib
import datetime
import logging
from decimal import Decimal
from unittest import mock

import pytest
from django.utils import timezone

from apps.commissioning.models import InvoiceReseller
from apps.commissioning.services.invoice_reminder import (
    bulk_send_invoice_reminders,
)
from apps.commissioning.tasks import run_bulk_invoice_reminder_send
from apps.commissioning.tests.factories import (
    DeliveryNoteResellerFactory,
    InvoiceResellerFactory,
    OrderFactory,
    ResellerFactory,
)
from apps.notifications.models import BackgroundJob
from apps.shared.tenants.models import Tenant

CTX = {
    "tenant_name": "Test Coop",
    "tenant_language": "de",
    "bank_details": "DE12 / GENODEF1XXX",
    "frontend_base_url": "https://test.example.org",
}


def _sent_invoice(reseller, **fields) -> InvoiceReseller:
    """A finalized invoice with its stored PDF, as one the reseller received."""
    return InvoiceResellerFactory(
        reseller=reseller, is_finalized=True, file="invoices/invoice.pdf", **fields
    )


@contextlib.contextmanager
def _reminder_log(caplog):
    """The service's log records in ``caplog``: the ``apps.*`` loggers don't
    propagate, so its handler goes onto the service's own logger."""
    service_logger = logging.getLogger("apps.commissioning.services.invoice_reminder")
    service_logger.addHandler(caplog.handler)
    try:
        yield
    finally:
        service_logger.removeHandler(caplog.handler)


def _records(caplog, event: str) -> list[logging.LogRecord]:
    return [record for record in caplog.records if event in record.getMessage()]


@pytest.mark.django_db
class TestBulkSendInvoiceReminders:
    def test_an_invoice_without_a_stored_pdf_is_not_reminded(self, tenant):
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order = OrderFactory(reseller=reseller)
        DeliveryNoteResellerFactory(order=order)
        invoice = InvoiceResellerFactory(reseller=reseller, is_finalized=True)

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                side_effect=lambda dn_ids: {dn_id: invoice for dn_id in dn_ids},
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            result = bulk_send_invoice_reminders(
                order_ids=[str(order.id)], email_ctx=CTX
            )

        assert send_email.call_count == 0
        assert [row["error_code"] for row in result["errors"]] == ["pdf_missing"]

    def test_one_reseller_one_invoice_sends_one_email(self, tenant):
        """Baseline: one ticked order, one finalized invoice, one
        reseller with an email → one consolidated send. Confirms the
        ``EmailService.send_email`` call uses ``autospec=True``-safe
        instance-method binding.
        """
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order = OrderFactory(reseller=reseller)
        DeliveryNoteResellerFactory(order=order)
        invoice = _sent_invoice(reseller)

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                side_effect=lambda dn_ids: {dn_id: invoice for dn_id in dn_ids},
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            result = bulk_send_invoice_reminders(
                order_ids=[str(order.id)],
                email_ctx={
                    "tenant_name": "Test Coop",
                    "tenant_language": "de",
                    "bank_details": "DE12 3456 / GENODEF1XXX",
                    "frontend_base_url": "https://test.example.org",
                },
            )

        assert result["successful"] == 1
        assert result["failed"] == 0
        assert send_email.call_count == 1

        from apps.shared.tenants.email_service import EmailService

        bound_self = send_email.call_args.args[0]
        assert isinstance(bound_self, EmailService)
        kwargs = send_email.call_args.kwargs
        assert kwargs["slug"] == "commissioning.invoice_reminder"
        assert kwargs["to_emails"] == ["reseller@example.org"]
        assert kwargs["related_object_type"] == "reseller"
        # The captured tenant context is threaded into the render context +
        # language, and the template gets dicts in the exact shape it
        # references — NOT raw model instances.
        assert kwargs["language"] == "de"
        ctx = kwargs["context"]
        assert ctx["tenant_name"] == "Test Coop"
        assert ctx["tenant"]["bank_details"] == "DE12 3456 / GENODEF1XXX"
        assert isinstance(ctx["reseller"], dict) and "name" in ctx["reseller"]
        # Invoices are pre-flattened to substitution-only HTML/text blobs
        # (no Django {% for %} loop, which the safe Mustache renderer can't do).
        assert invoice.full_number in ctx["invoices_table"]
        assert invoice.full_number in ctx["invoices_text"]

    def test_amounts_and_dates_are_written_the_way_the_tenant_writes_them(self, tenant):
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order = OrderFactory(reseller=reseller)
        DeliveryNoteResellerFactory(order=order)
        invoice = _sent_invoice(
            reseller,
            date=datetime.date(2025, 5, 1),
            due_date=datetime.date(2025, 5, 15),
        )

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                side_effect=lambda dn_ids: {dn_id: invoice for dn_id in dn_ids},
            ),
            mock.patch.object(
                InvoiceReseller,
                "sum_brutto",
                new_callable=mock.PropertyMock,
                return_value=Decimal("1234.5"),
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            bulk_send_invoice_reminders(
                order_ids=[str(order.id)],
                email_ctx={
                    "tenant_name": "Test Coop",
                    "tenant_language": "de",
                    "bank_details": "",
                    "frontend_base_url": "https://test.example.org",
                },
            )

        context = send_email.call_args.kwargs["context"]
        assert (
            f"{invoice.full_number} (1.234,50 €), ausgestellt am 01.05.2025, "
            "fällig am 15.05.2025"
        ) in context["invoices_text"]
        for cell in ("1.234,50 €", "01.05.2025", "15.05.2025"):
            assert f">{cell}</td>" in context["invoices_table"]

    @pytest.mark.parametrize(
        "invoice_name, greeting",
        [("Hofladen Sonnenschein", "Hofladen Sonnenschein"), (None, "")],
    )
    def test_a_contact_without_a_name_falls_back_to_the_invoice_name(
        self, tenant, invoice_name, greeting
    ):
        reseller = ResellerFactory(
            invoice_email="reseller@example.org",
            invoice_name=invoice_name,
            contact__company_name="",
            contact__first_name="",
            contact__last_name="",
        )
        order = OrderFactory(reseller=reseller)
        DeliveryNoteResellerFactory(order=order)
        invoice = _sent_invoice(reseller)

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                side_effect=lambda dn_ids: {dn_id: invoice for dn_id in dn_ids},
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            bulk_send_invoice_reminders(
                order_ids=[str(order.id)],
                email_ctx={
                    "tenant_name": "Test Coop",
                    "tenant_language": "de",
                    "bank_details": "",
                    "frontend_base_url": "https://test.example.org",
                },
            )

        assert send_email.call_args.kwargs["context"]["reseller"] == {"name": greeting}

    def test_multiple_invoices_for_same_reseller_send_one_email(self, tenant):
        """The consolidation guarantee: three overdue invoices for
        the SAME reseller produce ONE email listing all three — not
        three separate reminders.
        """
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        # Distinct delivery weeks: one Order per reseller per slot
        # (order_unique_reseller_slot). Consolidation is keyed by reseller, so
        # different weeks don't change the "3 invoices → 1 email" expectation.
        order_a = OrderFactory(reseller=reseller, delivery_week=15)
        order_b = OrderFactory(reseller=reseller, delivery_week=16)
        order_c = OrderFactory(reseller=reseller, delivery_week=17)
        DeliveryNoteResellerFactory(order=order_a)
        DeliveryNoteResellerFactory(order=order_b)
        DeliveryNoteResellerFactory(order=order_c)
        invoice_a = _sent_invoice(reseller)
        invoice_b = _sent_invoice(reseller)
        invoice_c = _sent_invoice(reseller)

        by_dn_id = {
            order_a.delivery_note.pk: invoice_a,
            order_b.delivery_note.pk: invoice_b,
            order_c.delivery_note.pk: invoice_c,
        }

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                return_value=by_dn_id,
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            result = bulk_send_invoice_reminders(
                order_ids=[str(order_a.id), str(order_b.id), str(order_c.id)],
            )

        assert result["successful"] == 3
        assert result["failed"] == 0
        # ONE outgoing email for three invoices — the consolidation
        # promise.
        assert send_email.call_count == 1
        # ONE email whose pre-flattened table lists all three invoice rows.
        invoices_table = send_email.call_args.kwargs["context"]["invoices_table"]
        for inv in (invoice_a, invoice_b, invoice_c):
            assert inv.full_number in invoices_table

    def test_an_order_deleted_meanwhile_is_reported_beside_the_sent_ones(self, tenant):
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        orders = [
            OrderFactory(reseller=reseller, delivery_week=week) for week in (15, 16)
        ]
        by_dn_id = {
            DeliveryNoteResellerFactory(order=order).pk: _sent_invoice(reseller)
            for order in orders
        }

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                return_value=by_dn_id,
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ),
        ):
            result = bulk_send_invoice_reminders(
                order_ids=[str(orders[0].id), "gone", str(orders[1].id)], email_ctx=CTX
            )

        assert result["total_processed"] == 3
        assert (result["successful"], result["failed"]) == (2, 1)
        (error,) = result["errors"]
        assert (error["order_id"], error["error_code"]) == ("gone", "order_not_found")

    def test_a_selection_of_unknown_orders_only_counts_each_as_failed(self, tenant):
        result = bulk_send_invoice_reminders(
            order_ids=["gone-1", "gone-2"], email_ctx=CTX
        )

        assert result["total_processed"] == 2
        assert (result["successful"], result["failed"]) == (0, 2)
        assert [row["order_id"] for row in result["errors"]] == ["gone-1", "gone-2"]

    def test_an_invoice_over_several_orders_is_listed_once(self, tenant):
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        orders = [OrderFactory(reseller=reseller, day_number=day) for day in range(3)]
        for order in orders:
            DeliveryNoteResellerFactory(order=order)
        invoice = _sent_invoice(reseller)

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                side_effect=lambda dn_ids: {dn_id: invoice for dn_id in dn_ids},
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            result = bulk_send_invoice_reminders(
                order_ids=[str(order.id) for order in orders], email_ctx=CTX
            )

        context = send_email.call_args.kwargs["context"]
        assert context["invoices_table"].count("<tr>") == 1
        assert len(context["invoices_text"].strip().splitlines()) == 1
        # Every ticked order is still reported.
        assert {row["order_id"] for row in result["results"]} == {
            str(order.id) for order in orders
        }

    def test_progress_callback_receives_one_snapshot_per_reseller_bucket(self, tenant):
        """The Huey wrapper relies on ``progress_cb`` firing once per
        per-reseller iteration so the polling drawer's progress bar
        moves in real time. Two resellers → two snapshots, monotonic
        ``processed`` count, final snapshot has ``processed=total``.
        """
        reseller_a = ResellerFactory(invoice_email="a@example.org")
        reseller_b = ResellerFactory(invoice_email="b@example.org")
        order_a = OrderFactory(reseller=reseller_a)
        order_b = OrderFactory(reseller=reseller_b)
        DeliveryNoteResellerFactory(order=order_a)
        DeliveryNoteResellerFactory(order=order_b)
        invoice_a = _sent_invoice(reseller_a)
        invoice_b = _sent_invoice(reseller_b)
        by_dn_id = {
            order_a.delivery_note.pk: invoice_a,
            order_b.delivery_note.pk: invoice_b,
        }

        snapshots: list[dict] = []

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                return_value=by_dn_id,
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ),
        ):
            bulk_send_invoice_reminders(
                order_ids=[str(order_a.id), str(order_b.id)],
                progress_cb=lambda p: snapshots.append(p),
            )

        assert len(snapshots) == 2
        assert [s["processed"] for s in snapshots] == [1, 2]
        assert snapshots[-1]["total"] == 2
        assert snapshots[-1]["successful"] == 2

    def test_progress_is_bucket_consistent_with_multiple_invoices(self, tenant):
        """A reseller with multiple invoices is ONE bucket → one email → one
        progress increment. ``successful`` / ``failed`` must count BUCKETS, not
        per-invoice result rows — counting rows would emit
        ``{processed:1, successful:3, failed:-2, total:1}`` (successful > total,
        negative failed) for this exact shape."""
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order_a = OrderFactory(reseller=reseller, delivery_week=15)
        order_b = OrderFactory(reseller=reseller, delivery_week=16)
        order_c = OrderFactory(reseller=reseller, delivery_week=17)
        DeliveryNoteResellerFactory(order=order_a)
        DeliveryNoteResellerFactory(order=order_b)
        DeliveryNoteResellerFactory(order=order_c)
        invoice_a = _sent_invoice(reseller)
        invoice_b = _sent_invoice(reseller)
        invoice_c = _sent_invoice(reseller)
        by_dn_id = {
            order_a.delivery_note.pk: invoice_a,
            order_b.delivery_note.pk: invoice_b,
            order_c.delivery_note.pk: invoice_c,
        }

        snapshots: list[dict] = []

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                return_value=by_dn_id,
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ),
        ):
            bulk_send_invoice_reminders(
                order_ids=[str(order_a.id), str(order_b.id), str(order_c.id)],
                progress_cb=lambda p: snapshots.append(p),
            )

        # One reseller bucket → one snapshot, all counters bucket-granular.
        assert len(snapshots) == 1
        assert snapshots[0] == {
            "processed": 1,
            "successful": 1,
            "failed": 0,
            "total": 1,
        }
        # Guard the specific corruption directly.
        assert snapshots[0]["successful"] <= snapshots[0]["total"]
        assert snapshots[0]["failed"] >= 0

    def test_an_invoice_is_reminded_once_a_day(self, tenant):
        """A retry / re-click of the bulk reminder on the same day leaves out
        an invoice already reminded and reports it as already sent."""
        from apps.commissioning.models import ReminderSending

        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order = OrderFactory(reseller=reseller)
        DeliveryNoteResellerFactory(order=order)
        invoice = _sent_invoice(reseller)

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                side_effect=lambda dn_ids: {dn_id: invoice for dn_id in dn_ids},
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            first = bulk_send_invoice_reminders(
                order_ids=[str(order.id)], email_ctx=CTX
            )
            second = bulk_send_invoice_reminders(
                order_ids=[str(order.id)], email_ctx=CTX
            )

        assert send_email.call_count == 1
        assert first["results"][0].get("already_sent") is None
        assert second["successful"] == 1
        assert second["failed"] == 0
        assert second["results"][0]["already_sent"] is True
        assert ReminderSending.objects.filter(invoice=invoice).count() == 1

    def test_another_invoice_of_the_reseller_is_reminded_the_same_day(self, tenant):
        """A second run the same day reminds the reseller of the invoice the
        first one didn't cover, and lists only that one."""
        from apps.commissioning.models import ReminderSending

        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order_a = OrderFactory(reseller=reseller, delivery_week=15)
        order_b = OrderFactory(reseller=reseller, delivery_week=16)
        DeliveryNoteResellerFactory(order=order_a)
        DeliveryNoteResellerFactory(order=order_b)
        invoice_a = _sent_invoice(reseller)
        invoice_b = _sent_invoice(reseller)
        by_dn_id = {
            order_a.delivery_note.pk: invoice_a,
            order_b.delivery_note.pk: invoice_b,
        }

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                return_value=by_dn_id,
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            bulk_send_invoice_reminders(order_ids=[str(order_a.id)], email_ctx=CTX)
            second = bulk_send_invoice_reminders(
                order_ids=[str(order_a.id), str(order_b.id)], email_ctx=CTX
            )

        assert send_email.call_count == 2
        invoices_table = send_email.call_args.kwargs["context"]["invoices_table"]
        assert f"<strong>{invoice_b.full_number}</strong>" in invoices_table
        assert f"<strong>{invoice_a.full_number}</strong>" not in invoices_table
        outcome = {
            row["order_id"]: row.get("already_sent") for row in second["results"]
        }
        assert outcome == {str(order_a.id): True, str(order_b.id): None}
        assert ReminderSending.objects.filter(reseller=reseller).count() == 2

    def test_a_row_without_an_invoice_counts_for_the_resellers_invoices(self, tenant):
        """A reminder row that records only the reseller and the day leaves
        every invoice of that reseller out that day."""
        from apps.commissioning.models import ReminderSending

        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order = OrderFactory(reseller=reseller)
        DeliveryNoteResellerFactory(order=order)
        invoice = _sent_invoice(reseller)
        ReminderSending.objects.create(reseller=reseller, sent_on=timezone.localdate())

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                side_effect=lambda dn_ids: {dn_id: invoice for dn_id in dn_ids},
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            result = bulk_send_invoice_reminders(
                order_ids=[str(order.id)], email_ctx=CTX
            )

        assert send_email.call_count == 0
        assert result["results"][0]["already_sent"] is True

    def test_a_send_that_raises_is_logged_and_reported_as_not_sent(
        self, tenant, caplog
    ):
        from apps.commissioning.models import ReminderSending

        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order = OrderFactory(reseller=reseller)
        DeliveryNoteResellerFactory(order=order)
        invoice = _sent_invoice(reseller)

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                side_effect=lambda dn_ids: {dn_id: invoice for dn_id in dn_ids},
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                side_effect=AttributeError("'NoneType' has no attribute 'name'"),
            ),
            _reminder_log(caplog),
        ):
            result = bulk_send_invoice_reminders(
                order_ids=[str(order.id)], email_ctx=CTX
            )

        assert (result["successful"], result["failed"]) == (0, 1)
        (error,) = result["errors"]
        assert error["order_id"] == str(order.id)
        assert error["order_number"] == order.full_number
        assert error["error_code"] == "not_sent_check_log"
        assert error["success"] is False
        assert "NoneType" not in error["error"]
        record = _records(caplog, "invoice_reminder.send_failed")[0]
        assert record.exc_info is not None
        assert str(reseller.id) in record.getMessage()
        assert not ReminderSending.objects.filter(invoice=invoice).exists()

    def test_a_raising_send_counts_its_reseller_once_in_the_progress(self, tenant):
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order_a = OrderFactory(reseller=reseller, delivery_week=15)
        order_b = OrderFactory(reseller=reseller, delivery_week=16)
        DeliveryNoteResellerFactory(order=order_a)
        DeliveryNoteResellerFactory(order=order_b)
        by_dn_id = {
            order_a.delivery_note.pk: _sent_invoice(reseller),
            order_b.delivery_note.pk: _sent_invoice(reseller),
        }
        snapshots: list[dict] = []

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                return_value=by_dn_id,
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                side_effect=ValueError("template broke"),
            ),
        ):
            result = bulk_send_invoice_reminders(
                order_ids=[str(order_a.id), str(order_b.id)],
                email_ctx=CTX,
                progress_cb=lambda p: snapshots.append(p),
            )

        (snapshot,) = snapshots
        assert snapshot == {"processed": 1, "successful": 0, "failed": 1, "total": 1}
        assert len(result["errors"]) == 2

    def test_an_order_that_cannot_be_read_is_logged_and_reported_as_not_sent(
        self, tenant, caplog
    ):
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order = OrderFactory(reseller=reseller)
        DeliveryNoteResellerFactory(order=order)

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                # Not an invoice: reading it raises AttributeError.
                side_effect=lambda dn_ids: {dn_id: object() for dn_id in dn_ids},
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
            _reminder_log(caplog),
        ):
            result = bulk_send_invoice_reminders(
                order_ids=[str(order.id)], email_ctx=CTX
            )

        assert send_email.call_count == 0
        (error,) = result["errors"]
        assert error["order_id"] == str(order.id)
        assert error["error_code"] == "not_sent_check_log"
        assert "attribute" not in error["error"]
        record = _records(caplog, "invoice_reminder.order_failed")[0]
        assert record.exc_info is not None
        assert str(order.id) in record.getMessage()

    @pytest.mark.parametrize(
        ("queued_kwargs", "farm_name", "bank_details"),
        [
            ({}, "Hof Sonne", "DE89370400440532013000 / COBADEFFXXX"),
            ({"email_ctx": CTX}, "Test Coop", "DE12 / GENODEF1XXX"),
        ],
        ids=["queued without a context", "queued with its context"],
    )
    def test_the_job_names_the_farm_and_its_bank_details(
        self, tenant, queued_kwargs, farm_name, bank_details
    ):
        Tenant.objects.filter(pk=tenant.pk).update(
            name="Hof Sonne",
            tenant_language="de",
            iban="DE89370400440532013000",
            sepa_creditor_bic="COBADEFFXXX",
        )
        reseller = ResellerFactory(invoice_email="reseller@example.org")
        order = OrderFactory(reseller=reseller)
        DeliveryNoteResellerFactory(order=order)
        invoice = _sent_invoice(reseller)
        job = BackgroundJob.objects.create(kind="invoice_reminder.bulk_send")

        with (
            mock.patch(
                "apps.commissioning.services.invoice_service."
                "InvoiceService.get_invoices_for_delivery_notes",
                side_effect=lambda dn_ids: {dn_id: invoice for dn_id in dn_ids},
            ),
            mock.patch(
                "apps.shared.tenants.email_service.EmailService.send_email",
                autospec=True,
                return_value=True,
            ) as send_email,
        ):
            run_bulk_invoice_reminder_send.call_local(
                schema_name=tenant.schema_name,
                job_id=str(job.id),
                order_ids=[str(order.id)],
                **queued_kwargs,
            )

        job.refresh_from_db()
        assert (job.status, job.error) == (BackgroundJob.STATUS_DONE, "")
        assert job.result["successful"] == 1
        kwargs = send_email.call_args.kwargs
        assert kwargs["language"] == "de"
        assert kwargs["context"]["tenant_name"] == farm_name
        assert kwargs["context"]["tenant"]["bank_details"] == bank_details
