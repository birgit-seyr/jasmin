"""Tests for ``DeliveryNoteService.send_to_reseller``.

Contract (mirrors InvoiceService.send_to_reseller — see
test_invoice_email_dispatch.py — but with one structural
difference: DN send is MANUAL only, triggered by the office user
via the ``send_to_reseller`` viewset action. There's no
``upload_pdf``-style auto-trigger to test.):

  * Best-effort: a transient SMTP failure must NOT raise. The DN
    was already legally finalized in a prior transaction (HGB §257
    / one-way finalize); a downstream email error must not roll
    that back.
  * On success the tracker pair is flipped:
        has_been_sent_to_reseller -> True
        has_been_sent_to_reseller_at -> now()
  * Both fields live in
    ``DeliveryNoteReseller.ALLOWED_FINALIZED_UPDATES`` so the
    flag-flip works post-finalize.
  * Short-circuit cases that MUST return False without sending:
      - No ``reseller.invoice_email`` configured
      - ``dn.file`` empty (PDF not uploaded yet)

We patch ``EmailService.send_email`` with ``autospec=True`` so the
mock keeps the same ``self`` binding as the real method — same
class-vs-instance protection as ``test_reseller_views.py``.
"""

from __future__ import annotations

import datetime
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.commissioning.services.delivery_note_service import DeliveryNoteService
from apps.commissioning.tests.factories import (
    DeliveryNoteResellerFactory,
    OrderFactory,
    ResellerFactory,
)
from apps.shared.tenants.email_service import EmailService
from core.tenant_db import connection

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


def _attach_pdf(
    dn, name: str = "lieferschein.pdf", body: bytes = b"%PDF-1.4 test"
) -> None:
    """Attach a stub PDF to ``dn.file``. The bytes aren't a valid
    PDF — the helpers only ``.read()`` them."""
    dn.file = SimpleUploadedFile(name, body, content_type="application/pdf")
    dn.save(update_fields=["file"])


@pytest.fixture
def reseller_with_email():
    return ResellerFactory(invoice_email="reseller@example.org")


@pytest.fixture
def finalized_dn_with_pdf(reseller_with_email):
    order = OrderFactory(reseller=reseller_with_email)
    dn = DeliveryNoteResellerFactory(
        order=order,
        is_finalized=True,
        date=datetime.date(2026, 6, 12),
    )
    _attach_pdf(dn)
    return dn


# ---------------------------------------------------------------------------
# send_to_reseller — contract tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_date_is_written_in_the_tenants_date_format(tenant, monkeypatch):
    monkeypatch.setattr(connection.tenant, "date_format", "MM-DD-YYYY")
    delivery_note = DeliveryNoteResellerFactory(date=datetime.date(2025, 5, 2))

    ctx = DeliveryNoteService._build_delivery_note_email_context(delivery_note)

    assert ctx["delivery_note"]["date"] == "05-02-2025"


@pytest.mark.django_db
def test_a_reseller_without_any_name_is_greeted_without_one(tenant):
    reseller = ResellerFactory(
        contact__company_name="", contact__first_name="", contact__last_name=""
    )
    delivery_note = DeliveryNoteResellerFactory(order=OrderFactory(reseller=reseller))

    ctx = DeliveryNoteService._build_delivery_note_email_context(delivery_note)

    assert ctx["reseller"]["name"] == ""


@pytest.mark.django_db
def test_a_second_upload_deletes_the_first_ones_file(
    tenant, django_capture_on_commit_callbacks
):
    delivery_note = DeliveryNoteResellerFactory(is_finalized=True)

    with django_capture_on_commit_callbacks(execute=True):
        first, second = (
            DeliveryNoteService.store_uploaded_pdf(
                delivery_note, SimpleUploadedFile("lieferschein.pdf", body)
            )
            for body in (b"%PDF first", b"%PDF second")
        )

    storage = second.file.storage
    assert not storage.exists(first.file.name)
    assert storage.open(second.file.name).read() == b"%PDF second"


@pytest.mark.django_db
class TestSendToReseller:
    def test_short_circuits_when_reseller_has_no_invoice_email(self, tenant):
        reseller = ResellerFactory(invoice_email=None)
        order = OrderFactory(reseller=reseller)
        dn = DeliveryNoteResellerFactory(order=order, is_finalized=True)
        _attach_pdf(dn)

        with mock.patch.object(
            EmailService, "send_email", autospec=True, return_value=True
        ) as send_email:
            assert DeliveryNoteService.send_to_reseller(dn) is False
        assert not send_email.called

        dn.refresh_from_db()
        assert dn.has_been_sent_to_reseller is False
        assert dn.has_been_sent_to_reseller_at is None

    def test_short_circuits_when_pdf_not_uploaded(self, tenant, reseller_with_email):
        order = OrderFactory(reseller=reseller_with_email)
        dn = DeliveryNoteResellerFactory(order=order, is_finalized=True)
        # No ``_attach_pdf`` here on purpose.

        with mock.patch.object(
            EmailService, "send_email", autospec=True, return_value=True
        ) as send_email:
            assert DeliveryNoteService.send_to_reseller(dn) is False
        assert not send_email.called

    def test_happy_path_flips_tracker_flags(self, tenant, finalized_dn_with_pdf):
        with mock.patch.object(
            EmailService, "send_email", autospec=True, return_value=True
        ) as send_email:
            assert DeliveryNoteService.send_to_reseller(finalized_dn_with_pdf) is True

        # ``autospec=True`` keeps ``self`` as the first positional
        # arg → asserts the helper hit the method via an instance,
        # not the class.
        assert send_email.called
        bound_self = send_email.call_args.args[0]
        assert isinstance(bound_self, EmailService)
        kwargs = send_email.call_args.kwargs
        assert kwargs["slug"] == "commissioning.delivery_note"
        assert kwargs["to_emails"] == ["reseller@example.org"]
        assert kwargs["purpose"] == "delivery_note:reseller"
        assert kwargs["related_object_type"] == "delivery_note"
        # No XML attachment — ZUGFeRD is invoice-only.
        assert len(kwargs["attachments"]) == 1
        filename, body, mimetype = kwargs["attachments"][0]
        assert filename.endswith(".pdf")
        assert mimetype == "application/pdf"
        assert body == b"%PDF-1.4 test"

        finalized_dn_with_pdf.refresh_from_db()
        assert finalized_dn_with_pdf.has_been_sent_to_reseller is True
        assert finalized_dn_with_pdf.has_been_sent_to_reseller_at is not None

    def test_does_not_raise_on_smtp_error(self, tenant, finalized_dn_with_pdf):
        """The DN is already legally finalized (HGB §257 one-way).
        A transient SMTP error must NOT bubble up — it would mislead
        the viewset caller into thinking the action itself failed."""
        import smtplib

        with mock.patch.object(
            EmailService,
            "send_email",
            autospec=True,
            side_effect=smtplib.SMTPException("simulated SMTP outage"),
        ):
            # Must not raise.
            assert DeliveryNoteService.send_to_reseller(finalized_dn_with_pdf) is False

        finalized_dn_with_pdf.refresh_from_db()
        assert finalized_dn_with_pdf.has_been_sent_to_reseller is False
        assert finalized_dn_with_pdf.has_been_sent_to_reseller_at is None
