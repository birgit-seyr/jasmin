"""The emails to resellers inside a host application: without the notifications
app there are no templates of the tenant's own, no email log and no background
jobs, and the host sets none of the platform's ``EMAIL_*`` settings. They go out
all the same, a bulk send within its request.
"""

from __future__ import annotations

import sys
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.core.mail.backends.smtp import EmailBackend
from django.db import connection
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.commissioning.models import OfferSending, ReminderSending
from apps.commissioning.services import (
    DeliveryNoteService,
    InvoiceService,
    OfferService,
)
from apps.commissioning.services.document_email import bulk_send_documents
from apps.commissioning.tests.factories import (
    JasminUserFactory,
    OfferFactory,
    OfferGroupFactory,
    OfferPdfFactory,
    ResellerFactory,
    ShareArticleFactory,
)
from apps.commissioning.tests.tests_services.test_document_email import (
    _order_with_final_invoice,
)
from apps.shared.errors import JobAlreadyRunning
from apps.shared.tenants.models import TenantEmailConfig, TenantSettings

pytestmark = pytest.mark.django_db

URL_OFFERS = reverse("bulk_send_offers_via_email")
URL_DOCUMENTS = reverse("bulk_send_documents_via_email")
URL_REMINDERS = reverse("bulk_send_invoice_reminders_via_email")
URL_RECEIPTS = reverse("bulk_send_payment_receipts_via_email")
URL_SET_TO_PAID = reverse("bulk_set_to_paid_documents")


@pytest.fixture
def host(tenant, settings, monkeypatch, tmp_path):
    """A deployment like Tapir's: what it lacks raises when it is touched."""
    settings.JASMIN_HOST = "tapir"
    settings.MEDIA_ROOT = tmp_path
    settings.SMTP_ALLOW_PRIVATE_HOSTS = True  # keeps the host check off the network
    for name in (
        "FRONTEND_BASE_URL",
        "EMAIL_HOST",
        "EMAIL_PORT",
        "EMAIL_HOST_USER",
        "EMAIL_HOST_PASSWORD",
        "EMAIL_USE_TLS",
        "EMAIL_USE_SSL",
        "EMAIL_TIMEOUT",
    ):
        if hasattr(settings, name):
            delattr(settings, name)
    # An import of either fails like that of an app that isn't installed.
    monkeypatch.setitem(sys.modules, "apps.notifications.models", None)
    monkeypatch.setitem(sys.modules, "apps.notifications.jobs", None)
    tenant.tenant_language = "de"
    tenant.save(update_fields=["tenant_language"])
    connection.set_tenant(tenant)


@pytest.fixture
def mail_server(host, tenant):
    return TenantEmailConfig.objects.create(
        tenant=tenant,
        smtp_host="smtp.example.org",
        smtp_port=587,
        smtp_use_tls=True,
        from_email="office@example.org",
        from_name="Hof e.V.",
        accounting_email="accounting@example.org",
        is_active=True,
    )


@pytest.fixture
def outbox():
    """Every email handed to the SMTP backend, built as it would go out."""
    sent = []

    def send_messages(backend, messages):
        for message in messages:
            message.message()
            sent.append(message)
        return len(messages)

    with mock.patch.object(EmailBackend, "send_messages", send_messages):
        yield sent


@pytest.fixture
def no_time_left(monkeypatch):
    """The time for a request is up after its first group."""
    monkeypatch.setattr(
        "apps.commissioning.services.bulk_email_direct.SEND_BUDGET_SECONDS", 0
    )


@pytest.fixture
def reseller():
    return ResellerFactory(invoice_email="orders@example.org", invoice_via_email=True)


def _html(message) -> str:
    return message.alternatives[0][0]


def _set(tenant, **values) -> None:
    settings, _ = TenantSettings.objects.get_or_create(
        tenant=tenant,
        valid_until=None,
        defaults={"valid_from": timezone.now() - timedelta(days=365)},
    )
    for name, value in values.items():
        setattr(settings, name, value)
    settings.save()


def _offer(offer_group, name="Salat", **values):
    values = {"price_1": Decimal("2.50"), "is_finalized": True, **values}
    return OfferFactory(
        offer_group=offer_group, share_article=ShareArticleFactory(name=name), **values
    )


def _offers_body(offer_group, *resellers) -> dict:
    return {
        "year": 2026,
        "delivery_week": 15,
        "offer_group": str(offer_group.id),
        "reseller_ids": [str(reseller.id) for reseller in resellers],
    }


class TestSingleEmails:
    def test_an_invoice_goes_to_the_reseller_and_to_accounting(
        self, mail_server, reseller, outbox
    ):
        _order, invoice = _order_with_final_invoice(reseller, 0)

        assert InvoiceService.send_to_reseller(invoice) is True
        assert InvoiceService.send_to_accounting(invoice) is True

        assert [message.to for message in outbox] == [
            ["orders@example.org"],
            ["accounting@example.org"],
        ]
        invoice.refresh_from_db()
        assert invoice.has_been_sent_to_reseller_at is not None

    def test_a_delivery_note_goes_to_the_reseller(self, mail_server, reseller, outbox):
        order, _invoice = _order_with_final_invoice(reseller, 0)

        assert DeliveryNoteService.send_to_reseller(order.delivery_note) is True

        assert outbox[0].to == ["orders@example.org"]
        assert outbox[0].from_email == '"Hof e.V." <office@example.org>'
        assert "X-Jasmin-Log-Ids" not in outbox[0].extra_headers

    def test_the_test_email_verifies_the_mail_server(self, mail_server, outbox):
        admin = JasminUserFactory(roles=["admin"])
        client = APIClient()
        client.force_authenticate(user=admin)

        response = client.post(
            reverse("tenant_email_config-test-email"),
            {"to_email": admin.email},
            format="json",
        )

        assert response.status_code == 200, response.data
        assert len(outbox) == 1
        mail_server.refresh_from_db()
        assert mail_server.is_verified is True


class TestBulkSendsWithinTheRequest:
    def _bodies(self, reseller) -> list[tuple[str, dict]]:
        order, _invoice = _order_with_final_invoice(reseller, 0)
        ids = [str(order.id)]
        offer_group = OfferGroupFactory()
        return [
            (URL_OFFERS, _offers_body(offer_group, reseller)),
            (URL_DOCUMENTS, {"ids": ids, "model": "invoice"}),
            (URL_DOCUMENTS, {"ids": ids, "model": "delivery_note"}),
            (URL_REMINDERS, {"ids": ids, "model": "invoice"}),
        ]

    def test_each_is_refused_without_a_mail_server(
        self, host, tenant, reseller, step_up_client
    ):
        TenantEmailConfig.objects.filter(tenant=tenant).delete()

        for url, request_body in self._bodies(reseller):
            response = step_up_client.post(url, request_body, format="json")

            assert response.status_code == 409, (url, response.data)
            assert response.data["code"] == "email_config.sending_not_set_up"

    def test_each_is_refused_while_another_request_sends_the_same_kind(
        self, mail_server, reseller, step_up_client, outbox
    ):
        bodies = self._bodies(reseller)
        # Postgres lets the connection that holds such a lock take it again, so
        # the other request needs a connection of its own.
        other = connection.copy()
        other.set_schema(connection.schema_name)
        try:
            with other.cursor() as cursor:
                for kind in ("offer", "invoice", "delivery_note", "invoice_reminder"):
                    cursor.execute(
                        "SELECT pg_advisory_lock(hashtext(%s))",
                        [f"{connection.schema_name}:bulk_email:{kind}.bulk_send"],
                    )
            responses = [
                step_up_client.post(url, request_body, format="json")
                for url, request_body in bodies
            ]
        finally:
            other.close()

        assert [response.status_code for response in responses] == [409] * 4
        assert {response.data["code"] for response in responses} == {
            "background_job.already_running"
        }
        assert outbox == []

    def test_documents_go_out_until_the_time_is_up(
        self, mail_server, reseller, step_up_client, outbox, no_time_left
    ):
        ids = [str(_order_with_final_invoice(reseller, day)[0].id) for day in range(3)]

        first = step_up_client.post(
            URL_DOCUMENTS, {"ids": ids, "model": "invoice"}, format="json"
        )
        second = step_up_client.post(
            URL_DOCUMENTS,
            {"ids": first.data["remaining_ids"], "model": "invoice"},
            format="json",
        )

        assert first.status_code == 200, first.data
        assert first.data["total_processed"] == 1
        assert first.data["successful"] == 1
        assert first.data["failed"] == 0
        assert [row["order_id"] for row in first.data["results"]] == ids[:1]
        assert first.data["remaining_ids"] == ids[1:]
        assert second.data["remaining_ids"] == ids[2:]
        assert len(outbox) == 2

    def test_a_document_already_sent_is_skipped_on_a_repeat(
        self, mail_server, reseller, step_up_client, outbox
    ):
        order, _invoice = _order_with_final_invoice(reseller, 0)
        # The same id twice is one document.
        request_body = {"ids": [str(order.id)] * 2, "model": "invoice"}

        first = step_up_client.post(URL_DOCUMENTS, request_body, format="json")
        second = step_up_client.post(URL_DOCUMENTS, request_body, format="json")

        assert first.data["total_processed"] == 1
        assert second.data["results"][0]["already_sent"] is True
        assert second.data["remaining_ids"] == []
        assert len(outbox) == 1

    def test_one_reminder_covers_all_selected_invoices_of_a_reseller(
        self, mail_server, reseller, step_up_client, outbox, no_time_left
    ):
        """Also when the time runs out: the orders of one reseller are never
        split over two requests."""
        other_reseller = ResellerFactory(invoice_email="other@example.org")
        first_order, first_invoice = _order_with_final_invoice(reseller, 0)
        other_order, _other = _order_with_final_invoice(other_reseller, 0)
        second_order, second_invoice = _order_with_final_invoice(reseller, 1)
        ids = [str(first_order.id), str(other_order.id), str(second_order.id)]

        response = step_up_client.post(
            URL_REMINDERS, {"ids": ids, "model": "invoice"}, format="json"
        )

        assert response.status_code == 200, response.data
        assert len(outbox) == 1
        assert first_invoice.full_number in outbox[0].body
        assert second_invoice.full_number in outbox[0].body
        assert response.data["successful"] == 2
        assert response.data["remaining_ids"] == [str(other_order.id)]
        assert ReminderSending.objects.filter(reseller=reseller).count() == 2

    def test_unknown_orders_are_reported_as_failed(
        self, mail_server, step_up_client, outbox
    ):
        response = step_up_client.post(
            URL_REMINDERS,
            {"ids": ["gone-1", "gone-2"], "model": "invoice"},
            format="json",
        )

        assert response.status_code == 200, response.data
        assert response.data["failed"] == 2
        assert [row["order_id"] for row in response.data["errors"]] == [
            "gone-1",
            "gone-2",
        ]
        assert response.data["remaining_ids"] == []

    def test_offers_go_out_once_per_reseller(
        self, mail_server, step_up_client, outbox, no_time_left
    ):
        offer_group = OfferGroupFactory()
        resellers = [
            ResellerFactory(offer_group=offer_group, contact__email=f"r{n}@example.org")
            for n in range(2)
        ]
        _offer(offer_group)
        for reseller in resellers:
            OfferPdfFactory(offer_group=offer_group, reseller=reseller)
        request_body = _offers_body(offer_group, *resellers)

        first = step_up_client.post(URL_OFFERS, request_body, format="json")
        second = step_up_client.post(
            URL_OFFERS,
            {**request_body, "reseller_ids": first.data["remaining_ids"]},
            format="json",
        )
        repeated = step_up_client.post(URL_OFFERS, request_body, format="json")

        assert first.status_code == 200, first.data
        assert first.data["errors"] == []
        assert first.data["remaining_ids"] == [str(resellers[1].id)]
        assert second.data["remaining_ids"] == []
        assert repeated.data["results"][0]["already_sent"] is True
        assert [message.to for message in outbox] == [
            ["r0@example.org"],
            ["r1@example.org"],
        ]
        assert OfferSending.objects.filter(offer_group=offer_group).count() == 2

    def test_a_failed_document_points_to_the_mail_server_settings(
        self, mail_server, reseller
    ):
        order, _invoice = _order_with_final_invoice(reseller, 0)

        with mock.patch.object(
            EmailBackend, "send_messages", side_effect=ConnectionRefusedError
        ):
            result = bulk_send_documents(order_ids=[str(order.id)], model="invoice")

        assert result["errors"][0]["error"] == (
            "The email could not be sent — check the mail server settings."
        )


class TestPaymentReceipts:
    """They go out with the request that marks the invoices as paid; what it has
    no time for comes back as ``remaining_receipt_ids``."""

    def _mark_as_paid(self, client, orders):
        return client.post(
            URL_SET_TO_PAID,
            {"ids": [str(order.id) for order in orders], "model": "invoice"},
            format="json",
        )

    def test_the_receipts_left_over_are_sent_by_the_next_request(
        self, mail_server, reseller, api_client, outbox, no_time_left
    ):
        pairs = [_order_with_final_invoice(reseller, day) for day in range(3)]

        paid = self._mark_as_paid(api_client, [order for order, _ in pairs])

        assert paid.status_code == 200, paid.data
        assert paid.data["successful"] == 3
        left = paid.data["remaining_receipt_ids"]
        assert len(left) == 2
        assert set(left) < {str(invoice.pk) for _, invoice in pairs}
        for _, invoice in pairs:
            invoice.refresh_from_db()
            assert invoice.has_been_paid is True
        assert len(outbox) == 1

        rest = api_client.post(URL_RECEIPTS, {"ids": left}, format="json")

        assert rest.status_code == 200, rest.data
        assert [row["invoice_id"] for row in rest.data["results"]] == left[:1]
        assert rest.data["results"][0]["invoice_number"]
        assert rest.data["remaining_ids"] == left[1:]
        assert len(outbox) == 2

    def test_nothing_is_left_over_when_the_time_was_enough(
        self, mail_server, reseller, api_client, outbox
    ):
        order, _invoice = _order_with_final_invoice(reseller, 0)

        response = self._mark_as_paid(api_client, [order])

        assert "remaining_receipt_ids" not in response.data
        assert [message.to for message in outbox] == [["orders@example.org"]]

    def test_an_invoice_set_back_to_unpaid_gets_no_receipt_and_no_row(
        self, mail_server, reseller, api_client, outbox
    ):
        _order, invoice = _order_with_final_invoice(reseller, 0)
        invoice.mark_as_paid()
        invoice.mark_as_unpaid()

        response = api_client.post(
            URL_RECEIPTS, {"ids": [str(invoice.pk)]}, format="json"
        )

        assert response.status_code == 200, response.data
        assert response.data["total_processed"] == 0
        assert response.data["results"] == response.data["errors"] == []
        assert outbox == []

    def test_a_receipt_that_does_not_go_out_is_named(
        self, mail_server, reseller, api_client
    ):
        _order, invoice = _order_with_final_invoice(reseller, 0)
        invoice.mark_as_paid()

        with mock.patch.object(
            EmailBackend, "send_messages", side_effect=ConnectionRefusedError
        ):
            response = api_client.post(
                URL_RECEIPTS, {"ids": [str(invoice.pk)]}, format="json"
            )

        assert response.data["failed"] == 1
        (row,) = response.data["errors"]
        assert row["invoice_id"] == str(invoice.pk)
        assert row["error_code"] == "not_sent_check_server"

    def test_the_payment_stands_when_sending_breaks(
        self, mail_server, reseller, api_client, outbox
    ):
        order, invoice = _order_with_final_invoice(reseller, 0)

        with mock.patch(
            "apps.commissioning.services.payment_receipts.send_within_request",
            side_effect=JobAlreadyRunning("still running"),
        ):
            response = self._mark_as_paid(api_client, [order])

        assert response.status_code == 200, response.data
        assert response.data["remaining_receipt_ids"] == [str(invoice.pk)]
        invoice.refresh_from_db()
        assert invoice.has_been_paid is True
        assert outbox == []

    def test_the_rest_is_refused_without_a_mail_server(
        self, host, tenant, reseller, api_client
    ):
        TenantEmailConfig.objects.filter(tenant=tenant).delete()

        response = api_client.post(URL_RECEIPTS, {"ids": ["invoice-1"]}, format="json")

        assert response.status_code == 409, response.data
        assert response.data["code"] == "email_config.sending_not_set_up"


class TestOfferEmail:
    """It lists the offers themselves: there is no order page to link to."""

    @pytest.fixture
    def offer_group(self):
        return OfferGroupFactory()

    @pytest.fixture
    def customer(self, offer_group):
        customer = ResellerFactory(
            offer_group=offer_group,
            contact__company_name="Müller & Söhne",
            contact__email="shop@example.org",
        )
        OfferPdfFactory(offer_group=offer_group, reseller=customer)
        return customer

    def _send(self, offer_group, customer) -> dict:
        return OfferService.bulk_send_offers_via_email(
            reseller_ids=[str(customer.id)],
            year=2026,
            delivery_week=15,
            offer_group=offer_group,
        )

    def test_it_holds_goods_amounts_and_tier_prices(
        self, mail_server, tenant, offer_group, customer, outbox
    ):
        _set(tenant, used_tiers_for_offers=[1, 5])
        _offer(
            offer_group,
            "Salat <grün>",
            size="L",
            unit="PCS",
            sort="Batavia",
            description="gewaschen",
            amount_per_pu=Decimal("12"),
            price_1=Decimal("1.20"),
            price_2=Decimal("1.05"),
            price_3=Decimal("9.99"),
        )

        self._send(offer_group, customer)

        html, text = _html(outbox[0]), outbox[0].body
        assert "Salat &lt;grün&gt;, groß" in html
        assert "Salat <grün>" not in html
        for shown in (
            "Batavia gewaschen",
            "12,00 Stk/VPE",
            "ab 1 VPE",
            "1,20 €/Stk",
            "ab 5 VPE",
            "1,05 €/Stk",
            "KW 15/2026",
        ):
            assert shown in html
            assert shown in text
        # The tenant uses two tiers, so the third price is never charged.
        assert "9,99" not in html + text
        assert "Salat <grün>, groß" in text
        assert "Hallo Müller & Söhne," in text
        assert "customer-orders" not in html + text
        assert outbox[0].attachments == [
            ("Angebot-KW15-2026.pdf", b"%PDF-1.4 offer", "application/pdf")
        ]

    def test_it_lists_the_goods_by_name_and_size(
        self, mail_server, offer_group, customer, outbox
    ):
        _offer(offer_group, "Zwiebeln")
        _offer(offer_group, "Äpfel")
        article = ShareArticleFactory(name="Salat")
        for size in ("L", "S"):
            OfferFactory(
                offer_group=offer_group,
                share_article=article,
                size=size,
                price_1=Decimal("2.50"),
                is_finalized=True,
            )

        self._send(offer_group, customer)

        body = outbox[0].body
        places = [
            body.index(f"- {article}")
            for article in ("Äpfel", "Salat, klein", "Salat, groß", "Zwiebeln")
        ]
        assert places == sorted(places)

    def test_it_gives_prices_per_packing_unit_where_the_tenant_does(
        self, mail_server, tenant, offer_group, customer, outbox
    ):
        _set(tenant, offer_prices_are_per_pu=True)
        _offer(offer_group, amount_per_pu=Decimal("2.5"), price_1=Decimal("3.10"))

        self._send(offer_group, customer)

        assert "7,75 €/VPE" in _html(outbox[0])

    def test_it_is_in_the_tenants_language(
        self, mail_server, tenant, offer_group, customer, outbox
    ):
        tenant.tenant_language = "en"
        tenant.save(update_fields=["tenant_language"])
        _offer(offer_group, "Lettuce")

        self._send(offer_group, customer)

        assert "From 1 PU" in outbox[0].body
        assert "To order, please reply to this email." in outbox[0].body

    def test_it_leaves_out_what_the_reseller_may_not_see(
        self, mail_server, offer_group, customer, outbox
    ):
        other = ResellerFactory(offer_group=offer_group)
        _offer(offer_group, "Own", reseller=customer)
        _offer(offer_group, "Other", reseller=other)
        _offer(offer_group, "Draft", is_finalized=False)
        _offer(offer_group, "Free", price_1=Decimal("0"))

        self._send(offer_group, customer)

        assert "Own" in outbox[0].body
        for hidden in ("Other", "Draft", "Free"):
            assert hidden not in outbox[0].body

    def test_a_reseller_without_any_offer_gets_no_email(
        self, mail_server, offer_group, customer, outbox
    ):
        _offer(offer_group, is_finalized=False)

        result = self._send(offer_group, customer)

        assert result["results"][0]["error"] == (
            "No finalized offer with a price for this reseller"
        )
        assert outbox == []
        assert not OfferSending.objects.filter(reseller=customer).exists()

    @pytest.mark.parametrize("instructions", [None, "", "<p><br></p>"])
    def test_it_asks_for_a_reply_without_instructions_of_the_farm(
        self, mail_server, offer_group, customer, outbox, instructions
    ):
        _set(mail_server.tenant, order_instructions_offer_reseller=instructions)
        _offer(offer_group)

        self._send(offer_group, customer)

        assert "Bestellungen bitte als Antwort auf diese E-Mail." in _html(outbox[0])
        assert "Bestellungen bitte als Antwort auf diese E-Mail." in outbox[0].body

    def test_it_holds_the_order_instructions_of_the_farm(
        self, mail_server, tenant, offer_group, customer, outbox
    ):
        _set(
            tenant,
            order_instructions_offer_reseller=(
                "<p><strong>Bestellen</strong> bis Donnerstag &amp; per Telefon.</p>"
                "<p>Danke!</p>"
            ),
        )
        _offer(offer_group)

        self._send(offer_group, customer)

        assert "<strong>Bestellen</strong> bis Donnerstag" in _html(outbox[0])
        assert "Bestellen bis Donnerstag & per Telefon.\nDanke!\n" in outbox[0].body
        assert "als Antwort auf diese E-Mail" not in outbox[0].body

    def test_the_order_instructions_keep_only_the_editors_formatting(
        self, mail_server, tenant, offer_group, customer, outbox
    ):
        _set(
            tenant,
            order_instructions_offer_reseller=(
                "<h2>Bestellen</h2><p><em>bis</em> <u>Do</u> "
                '<span style="color: rgb(230, 0, 0); position: fixed">rot</span></p>'
                '<ol><li>eins</li></ol><p><a href="https://farm.example/b">Shop</a> '
                '<a href="javascript:alert(1)">Klick</a></p>'
                '<img src="x" onerror="alert(2)"><script>alert(3)</script>'
                '<form action="https://evil.example"><input name="iban">'
                "<p>Formular</p></form>"
            ),
        )
        _offer(offer_group)

        self._send(offer_group, customer)

        html, text = _html(outbox[0]), outbox[0].body
        for kept in (
            "<h2>Bestellen</h2>",
            "<em>bis</em> <u>Do</u>",
            '<span style="color:rgb(230, 0, 0)">rot</span>',
            "<ol><li>eins</li></ol>",
            '<a href="https://farm.example/b" rel="noopener noreferrer">Shop</a>',
            '<a rel="noopener noreferrer">Klick</a>',
            "<p>Formular</p>",
        ):
            assert kept in html
        for dropped in ("javascript:", "onerror", "<img", "<script", "alert(3)"):
            assert dropped not in html
        for dropped in ("<form", "evil.example", "<input", "position"):
            assert dropped not in html
        assert "alert(3)" not in text


class TestOfferEmailOnItsOwn:
    """Where resellers have a login, the email keeps the link to the order form
    and lists no offers."""

    def test_the_context_holds_no_offers(self, tenant, settings, tmp_path):
        settings.MEDIA_ROOT = tmp_path
        offer_group = OfferGroupFactory()
        customer = ResellerFactory(offer_group=offer_group)
        _offer(offer_group)
        OfferPdfFactory(offer_group=offer_group, reseller=customer)

        with mock.patch(
            "apps.shared.tenants.email_service.EmailService.send_email",
            autospec=True,
            return_value=True,
        ) as send_email:
            OfferService.bulk_send_offers_via_email(
                reseller_ids=[str(customer.id)],
                year=2026,
                delivery_week=15,
                offer_group=offer_group,
            )

        assert set(send_email.call_args.kwargs["context"]) == {
            "tenant_name",
            "reseller",
            "offer",
            "offer_url",
        }
