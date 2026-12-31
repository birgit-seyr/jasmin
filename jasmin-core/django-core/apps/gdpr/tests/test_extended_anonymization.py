"""Tests for the extended anonymization pipeline.

Once ``GDPRService.check_retention_blocks`` passes, ``anonymize_user``
must scrub EVERY PII-bearing model, not just JasminUser + Member.

One test class per model the extended pipeline touches:

  - BillingProfile (encrypted IBAN / BIC / account_holder, mandate ref)
  - Reseller (invoice_* display fields) + ContactEntity (contact info)
  - UserInvitation (recipient email on historic invitations)
  - EmailLog (recipient on every email ever sent to them)
  - axes AccessLog (successful logins) + AccessAttempt +
    AccessFailureLog (failed logins) — purge entirely

Plus a guard test that the contact-shared safety branch leaves a
shared ContactEntity alone — important because a Reseller's contact
might also be referenced by a DeliveryStation, and we must not wipe
delivery-station data from under it.
"""

from __future__ import annotations

import datetime

import pytest
from axes.models import AccessAttempt, AccessFailureLog, AccessLog
from django.utils import timezone

from apps.commissioning.models import (
    ConsentDocument,
    ConsentRecord,
    UserInvitation,
)
from apps.commissioning.models.choices import ConsentKind, InvitationStatus
from apps.commissioning.services.consent_service import SUPERSEDED_REASON
from apps.commissioning.tests.factories import (
    ContactEntityFactory,
    JasminUserFactory,
    MemberFactory,
    ResellerFactory,
)
from apps.gdpr.services import GDPRService
from apps.notifications.models import EmailLog
from apps.payments.constants import PaymentMethodOptions
from apps.payments.models import BillingProfile
from apps.shared.errors import InvitationNotAcceptable
from apps.shared.invitations import accept_invitation
from apps.shared.support.models import (
    AuthorKind,
    SupportTicket,
    SupportTicketMessage,
)
from core.tenant_db import connection


@pytest.mark.django_db
class TestBillingProfileAnonymization:
    def test_sepa_fields_scrubbed(self, tenant):
        """All encrypted bank-identifier fields end up empty, the
        unique mandate reference is nulled, the profile is deactivated
        (so the SEPA-required-fields ``clean()`` check stops applying)."""
        user = JasminUserFactory(email="member@example.com")
        member = MemberFactory(user=user)
        profile = BillingProfile.objects.create(
            member=member,
            payment_method=PaymentMethodOptions.SEPA_DIRECT_DEBIT,
            iban="DE89370400440532013000",
            account_holder="Anna Member",
            sepa_mandate_reference="MND-2026-0001",
            sepa_mandate_signed_at=datetime.date(2026, 1, 5),
            is_active=True,
        )

        GDPRService.anonymize_user(user)

        profile.refresh_from_db()
        assert profile.iban == ""
        assert profile.account_holder == ""
        assert profile.sepa_mandate_reference is None
        assert profile.sepa_mandate_signed_at is None
        assert profile.sepa_mandate_first_use_at is None
        assert profile.is_active is False
        assert profile.payment_method == PaymentMethodOptions.BANK_TRANSFER

    def test_no_billing_profile_is_fine(self, tenant):
        """User without a BillingProfile (e.g. staff) doesn't crash."""
        user = JasminUserFactory()
        MemberFactory(user=user)
        # No BillingProfile created. Should still succeed.
        GDPRService.anonymize_user(user)

    def test_multiple_anonymizations_dont_collide_on_mandate_uniq(self, tenant):
        """``sepa_mandate_reference`` is ``unique=True``. After we set
        it to None on multiple anonymized profiles, Postgres treats
        NULLs as non-equal — so no UNIQUE-violation.

        IBAN is reused across all three profiles because: (a) it isn't
        a unique field on BillingProfile, (b) this test exercises
        mandate-reference handling, not IBAN handling, and (c) the
        ``IBANValidator`` on the model rejects fictional IBANs with
        manufactured tails — only known-valid IBANs satisfy mod-97."""
        valid_iban = "DE89370400440532013000"
        for i in range(3):
            user = JasminUserFactory(email=f"m{i}@example.com")
            member = MemberFactory(user=user)
            BillingProfile.objects.create(
                member=member,
                payment_method=PaymentMethodOptions.SEPA_DIRECT_DEBIT,
                iban=valid_iban,
                account_holder=f"M {i}",
                sepa_mandate_reference=f"MND-2026-{i:04d}",
                sepa_mandate_signed_at=datetime.date(2026, 1, 5),
                is_active=True,
            )
            GDPRService.anonymize_user(user)

        # All three profiles should have NULL mandate references with
        # no constraint violation.
        assert (
            BillingProfile.objects.filter(sepa_mandate_reference__isnull=True).count()
            == 3
        )


@pytest.mark.django_db
class TestConsentRecordAnonymization:
    def test_the_withdrawal_reason_goes_and_the_superseded_marker_stays(self, tenant):
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        document = ConsentDocument.objects.create(
            kind=ConsentKind.PRIVACY,
            version="2026-05-20",
            locale="de",
            title="Datenschutzerklärung",
            body="Text",
            valid_from=datetime.date(2026, 5, 18),
        )
        revoked_at = timezone.now() + datetime.timedelta(minutes=1)
        withdrawn, superseded = (
            ConsentRecord.objects.create(
                member=member,
                document=document,
                revoked_at=revoked_at,
                revoked_reason=reason,
            )
            for reason in ("I am moving to Graz", SUPERSEDED_REASON)
        )

        GDPRService.anonymize_user(user)

        withdrawn.refresh_from_db()
        superseded.refresh_from_db()
        assert withdrawn.revoked_reason == ""
        assert withdrawn.revoked_at == revoked_at
        assert superseded.revoked_reason == SUPERSEDED_REASON


@pytest.mark.django_db
class TestResellerAnonymization:
    def test_invoice_display_fields_scrubbed(self, tenant):
        user = JasminUserFactory()
        reseller = ResellerFactory(
            linked_user=user,
            name_for_member_pages="Big Customer GmbH",
            invoice_name="Big Customer GmbH",
            invoice_name2="z.H. Anna Müller",
            invoice_address="Hauptstr. 1",
            invoice_plz="10115",
            invoice_city="Berlin",
            invoice_email="billing@bigcustomer.example",
            note="VIP customer, calls every Friday",
            is_active_reseller=True,
        )

        GDPRService.anonymize_user(user)

        reseller.refresh_from_db()
        assert reseller.name_for_member_pages == "Gelöscht"
        assert reseller.invoice_name is None
        assert reseller.invoice_name2 is None
        assert reseller.invoice_address is None
        assert reseller.invoice_plz is None
        assert reseller.invoice_city is None
        assert reseller.invoice_email is None
        assert reseller.note is None
        assert reseller.is_active_reseller is False
        # ``linked_user`` OneToOne is released so the same user pk is
        # never re-associated to this stale Reseller.
        assert reseller.linked_user_id is None

    def test_organic_certification_removed(self, tenant):
        import datetime

        from apps.commissioning.models import OrganicCertificate

        user = JasminUserFactory()
        reseller = ResellerFactory(
            linked_user=user, organic_control_number="DE-ÖKO-006-12345"
        )
        other = ResellerFactory(organic_control_number="DE-ÖKO-006-99999")
        for holder in (reseller, other):
            OrganicCertificate.objects.create(
                reseller=holder,
                certificate_number="C-1",
                link="https://certificates.example/c-1",
                valid_from=datetime.date(2024, 1, 1),
            )

        GDPRService.anonymize_user(user)

        reseller.refresh_from_db()
        other.refresh_from_db()
        assert reseller.organic_control_number is None
        assert not reseller.organic_certificates.exists()
        assert other.organic_control_number == "DE-ÖKO-006-99999"
        assert other.organic_certificates.count() == 1

    def test_the_erasure_leaves_document_files_to_the_nightly_rule(
        self, tenant, settings, tmp_path
    ):
        """A sole trader's invoice and delivery-note PDFs and the ZUGFeRD XML
        embed their name and address in cleartext. They follow their own
        retention, on a finalized invoice too, and the rows stay."""
        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage

        from apps.commissioning.models import InvoiceReseller
        from apps.commissioning.tests.factories import (
            DeliveryNoteResellerFactory,
            InvoiceResellerFactory,
            OrderFactory,
        )
        from apps.gdpr.services.expired_files import delete_expired_files

        settings.MEDIA_ROOT = tmp_path
        user = JasminUserFactory()
        reseller = ResellerFactory(linked_user=user)

        old = datetime.date(2015, 12, 31)
        invoice = InvoiceResellerFactory(reseller=reseller, date=old)
        invoice.file.save("inv.pdf", ContentFile(b"%PDF name+address"), save=True)
        invoice.xml_file.save("inv.xml", ContentFile(b"<zugferd/>"), save=True)
        note = DeliveryNoteResellerFactory(
            order=OrderFactory(reseller=reseller), date=old
        )
        note.file.save("dn.pdf", ContentFile(b"%PDF name+address"), save=True)
        # Paid, as an open invoice blocks the erasure.
        InvoiceReseller.objects.filter(pk=invoice.pk).update(
            is_finalized=True, has_been_paid=True
        )
        names = [invoice.file.name, invoice.xml_file.name, note.file.name]

        GDPRService.anonymize_user(user)

        invoice.refresh_from_db()
        note.refresh_from_db()
        assert [invoice.file, invoice.xml_file, note.file] == names
        assert all(default_storage.exists(name) for name in names)

        assert delete_expired_files(tenant) == 3
        invoice.refresh_from_db()
        note.refresh_from_db()
        assert not any([invoice.file, invoice.xml_file, note.file])
        assert not any(default_storage.exists(name) for name in names)

    def test_audit_entries_of_a_deleted_draft_order_are_scrubbed(self, tenant):
        """A draft order deleted before the erasure — with its lines and its
        delivery note — is found through the foreign keys its audit entries
        store, and every entry of it is blanked."""
        from auditlog.models import LogEntry
        from django.contrib.contenttypes.models import ContentType

        from apps.commissioning.models import (
            DeliveryNoteReseller,
            Order,
            OrderContent,
        )
        from apps.commissioning.tests.factories import (
            DeliveryNoteResellerFactory,
            OrderContentFactory,
            OrderFactory,
        )

        user = JasminUserFactory()
        reseller = ResellerFactory(linked_user=user)
        order = OrderFactory(reseller=reseller)
        line = OrderContentFactory(order=order)
        note = DeliveryNoteResellerFactory(order=order)
        deleted = [
            (Order, order.pk),
            (OrderContent, line.pk),
            (DeliveryNoteReseller, note.pk),
        ]
        # Removing the last line removes the empty order, and its delivery
        # note with it.
        line.delete()

        GDPRService.anonymize_user(user)

        for model, pk in deleted:
            entries = LogEntry.objects.filter(
                content_type=ContentType.objects.get_for_model(model),
                object_pk=str(pk),
            )
            assert entries.filter(action=LogEntry.Action.DELETE).exists(), model
            for entry in entries:
                assert entry.changes is None
                assert entry.object_repr == "[anonymised]"

    def test_audit_entries_of_crate_rows_are_scrubbed(self, tenant):
        """The crate rows of the reseller's orders, delivery notes and invoices
        are found through their live rows and, once deleted, through the
        foreign keys their audit entries store: an order's crate row through
        its order or the order line it came with."""
        from decimal import Decimal

        from auditlog.models import LogEntry
        from django.contrib.contenttypes.models import ContentType

        from apps.commissioning.models import (
            CrateContentInvoiceReseller,
            CrateDeliveryNoteContent,
            CrateOrderContent,
        )
        from apps.commissioning.tests.factories import (
            CrateFactory,
            DeliveryNoteResellerFactory,
            InvoiceResellerFactory,
            OrderContentFactory,
            OrderFactory,
        )

        user = JasminUserFactory()
        reseller = ResellerFactory(linked_user=user)
        order = OrderFactory(reseller=reseller)
        line = OrderContentFactory(order=order)
        crate = CrateFactory()
        row = {
            "crate_type": crate,
            "amount": 1,
            "price_per_unit": Decimal("2.00"),
            "tax_rate": Decimal("19.00"),
            "note": "Hof Müller holt selbst ab",
        }
        added = CrateOrderContent.objects.create(order=order, **row)
        with_line = CrateOrderContent.objects.create(order_content=line, **row)
        on_note = CrateDeliveryNoteContent.objects.create(
            delivery_note=DeliveryNoteResellerFactory(order=order), **row
        )
        on_invoice = CrateContentInvoiceReseller.objects.create(
            invoice=InvoiceResellerFactory(reseller=reseller), **row
        )
        rows = [(type(r), r.pk) for r in (added, with_line, on_note, on_invoice)]
        with_line.delete()
        on_invoice.delete()

        GDPRService.anonymize_user(user)

        for model, pk in rows:
            entries = LogEntry.objects.filter(
                content_type=ContentType.objects.get_for_model(model),
                object_pk=str(pk),
            )
            assert entries.exists(), model
            for entry in entries:
                assert entry.changes is None
                assert entry.object_repr == "[anonymised]"

    def test_no_reseller_link_is_fine(self, tenant):
        """Pure staff user with no Reseller doesn't crash."""
        user = JasminUserFactory()
        GDPRService.anonymize_user(user)


@pytest.mark.django_db
class TestContactEntityAnonymization:
    def test_solo_contact_is_wiped(self, tenant):
        """Contact referenced ONLY by the user's Reseller → safe to wipe."""
        contact = ContactEntityFactory(
            company_name="Solo GmbH",
            email="solo@example.com",
            phone="+49 30 1234",
            iban="DE89370400440532013000",
        )
        user = JasminUserFactory()
        ResellerFactory(linked_user=user, contact=contact)

        GDPRService.anonymize_user(user)

        contact.refresh_from_db()
        assert contact.company_name == "Gelöscht"
        assert contact.email is None
        assert contact.phone is None
        assert contact.iban == ""
        assert contact.address == "Gelöscht"
        assert contact.zip_code == "00000"

    # NB: a contact can be shared between a reseller and a delivery station,
    # but NOT between two resellers — that's enforced by the
    # ``reseller_unique_contact`` partial unique constraint (regression test in
    # ``test_reseller_delivery_station_service.py``). The "shared contact kept"
    # GDPR behaviour is therefore exercised via the reseller + delivery-station
    # case below.
    def test_shared_contact_kept_when_delivery_station_uses_it(self, tenant):
        """A delivery station runs on the reseller's contact: the row stays
        for the station, loses the order address no station uses, and the
        deletion log says so."""
        from auditlog.models import LogEntry
        from django.contrib.contenttypes.models import ContentType

        from apps.commissioning.models import ContactEntity, DeliveryStation

        contact = ContactEntityFactory(
            company_name="Pickup Point Marzahn",
            email="pickup@example.com",
            order_email="orders@example.com",
            iban="DE89370400440532013000",
        )
        contact.order_email = "purchasing@example.com"
        contact.phone = "+49 30 1234"
        contact.save()
        user = JasminUserFactory()
        reseller = ResellerFactory(linked_user=user, contact=contact)
        DeliveryStation.objects.create(contact=contact, short_name="Marzahn")
        assert GDPRService.contact_kept_for_station(reseller) is True

        deletion_log = GDPRService.anonymize_user(user)

        contact.refresh_from_db()
        assert contact.company_name == "Pickup Point Marzahn"
        assert contact.email == "pickup@example.com"
        assert contact.phone == "+49 30 1234"
        assert contact.iban == "DE89370400440532013000"
        assert contact.order_email is None
        assert "contact record stays" in deletion_log.description
        assert GDPRService.contact_kept_for_station(reseller) is True
        entries = LogEntry.objects.filter(
            content_type=ContentType.objects.get_for_model(ContactEntity),
            object_pk=contact.pk,
        )
        assert entries.filter(changes__has_key="phone").exists()
        assert not entries.filter(changes__has_key="order_email").exists()

    def test_solo_contact_is_not_reported_as_kept(self, tenant):
        user = JasminUserFactory()
        reseller = ResellerFactory(linked_user=user)
        assert GDPRService.contact_kept_for_station(reseller) is False

        deletion_log = GDPRService.anonymize_user(user)

        assert "all personal data anonymized" in deletion_log.description
        assert GDPRService.contact_kept_for_station(None) is False


@pytest.mark.django_db
class TestResellerDocumentNotes:
    """The free text on a reseller's orders, delivery notes and invoices goes
    with the erasure, on finalized documents too; what the documents say about
    the goods stays."""

    def _documents_with_notes(self):
        from apps.commissioning.models import InvoiceReseller, Order
        from apps.commissioning.tests.tests_lifecycle.test_user_deletion import (
            _finalized_documents,
        )

        documents = _finalized_documents(JasminUserFactory(), notes="bei Huber abgeben")
        Order.objects.filter(pk=documents.order.pk).update(note="ruft vorher an")
        InvoiceReseller.objects.filter(pk=documents.invoice.pk).update(
            note="Frau Huber zahlt bar"
        )
        return documents

    def test_notes_are_cleared_and_the_lines_stay(self, tenant):
        from apps.commissioning.services.invoice_hash import find_drifted_invoices

        documents = self._documents_with_notes()
        reseller = documents.order.reseller
        # A delivery note itself has no note; its lines do.
        with_notes = [
            row
            for row in documents.rows()
            if getattr(type(row).objects.get(pk=row.pk), "note", None)
        ]
        assert len(with_notes) == 8

        GDPRService._anonymize_reseller(reseller)

        for row in documents.rows():
            stored = type(row).objects.get(pk=row.pk)
            assert getattr(stored, "note", None) is None, row._meta.label
            assert stored.is_finalized is True
        line = documents.invoice.items.get()
        assert line.amount is not None
        assert line.price_per_unit is not None
        drifted = {record["id"] for record in find_drifted_invoices()}
        assert documents.invoice.pk not in drifted

    def test_another_resellers_notes_stay(self, tenant):
        erased = self._documents_with_notes()
        kept = self._documents_with_notes()

        GDPRService._anonymize_reseller(erased.order.reseller)

        for row in kept.rows():
            if hasattr(row, "note"):
                assert type(row).objects.get(pk=row.pk).note, row._meta.label

    def test_preview_counts_the_rows_with_a_note(self, tenant):
        from apps.gdpr.services.subjects import ErasureSubject

        documents = self._documents_with_notes()
        subject = ErasureSubject.of_reseller(documents.order.reseller)

        preview = GDPRService.preview_subject_deletion(subject)

        rows = {entry["model"]: entry["row_count"] for entry in preview["models"]}
        for label in (
            "commissioning.Order",
            "commissioning.OrderContent",
            "commissioning.CrateOrderContent",
            "commissioning.DeliveryNoteContent",
            "commissioning.CrateDeliveryNoteContent",
            "commissioning.InvoiceReseller",
            "commissioning.InvoiceResellerContent",
            "commissioning.CrateContentInvoiceReseller",
        ):
            assert rows[label] == 1, label
        assert preview["contact_kept_for_station"] is False

    def test_preview_says_that_a_station_host_s_contact_stays(self, tenant):
        from apps.commissioning.models import DeliveryStation
        from apps.gdpr.services.subjects import ErasureSubject

        reseller = ResellerFactory()
        DeliveryStation.objects.create(contact=reseller.contact, short_name="Hof")

        preview = GDPRService.preview_subject_deletion(
            ErasureSubject.of_reseller(reseller)
        )

        assert preview["contact_kept_for_station"] is True
        models = {entry["model"] for entry in preview["models"]}
        assert "commissioning.ContactEntity" not in models

    def test_the_copies_on_the_planned_amounts_are_cleared(self, tenant):
        """An order line's note is copied to its planned harvest, purchase,
        washing and cleaning amounts, which the lists print."""
        from apps.commissioning.tests.factories import (
            OrderContentFactory,
            OrderFactory,
            TheoreticalCleanAmountFactory,
            TheoreticalHarvestFactory,
            TheoreticalPurchaseFactory,
            TheoreticalWashAmountFactory,
        )
        from apps.gdpr.services.subjects import ErasureSubject

        def planned_for(reseller):
            line = OrderContentFactory(order=OrderFactory(reseller=reseller))
            return [
                factory(
                    share_content=None, order_content=line, note="bei Huber abgeben"
                )
                for factory in (
                    TheoreticalHarvestFactory,
                    TheoreticalPurchaseFactory,
                    TheoreticalWashAmountFactory,
                    TheoreticalCleanAmountFactory,
                )
            ]

        reseller = ResellerFactory()
        erased = planned_for(reseller)
        kept = planned_for(ResellerFactory())
        preview = GDPRService.preview_subject_deletion(
            ErasureSubject.of_reseller(reseller)
        )
        counted = {entry["model"]: entry["row_count"] for entry in preview["models"]}

        GDPRService._anonymize_reseller(reseller)

        for row in erased:
            assert counted[row._meta.label] == 1
            row.refresh_from_db()
            assert row.note is None, row._meta.label
            assert row.amount == 50
        for row in kept:
            row.refresh_from_db()
            assert row.note == "bei Huber abgeben", row._meta.label


@pytest.mark.django_db
class TestUserInvitationAnonymization:
    def test_recipient_email_replaced(self, tenant):
        user = JasminUserFactory(email="invitee@example.com")
        member = MemberFactory(user=user)
        UserInvitation.objects.create(
            user=user,
            member=member,
            email="invitee@example.com",
            status="accepted",
        )
        UserInvitation.objects.create(
            user=user,
            member=member,
            email="invitee+alt@example.com",
            status="expired",
        )

        GDPRService.anonymize_user(user)

        emails = list(
            UserInvitation.objects.filter(user=user).values_list("email", flat=True)
        )
        # Both rows scrubbed; statuses preserved (verified separately).
        assert all(e == f"deleted_{user.pk}@deleted.invalid" for e in emails)
        statuses = set(
            UserInvitation.objects.filter(user=user).values_list("status", flat=True)
        )
        assert statuses == {"accepted", "expired"}

    def test_an_open_link_no_longer_activates_the_erased_login(self, tenant):
        user = JasminUserFactory(
            email="open@example.com", account_status="pending_invitation"
        )
        invitation = UserInvitation.objects.create(
            user=user, email="open@example.com", status=InvitationStatus.SENT
        )

        GDPRService.anonymize_user(user)

        invitation.refresh_from_db()
        assert invitation.status == InvitationStatus.CANCELLED
        assert invitation.email == f"deleted_{user.pk}@deleted.invalid"
        with pytest.raises(InvitationNotAcceptable):
            accept_invitation(token=str(invitation.token), password="N3wPass!Long123")
        user.refresh_from_db()
        assert user.account_status == "inactive"
        assert user.is_active is False


@pytest.mark.django_db
class TestEmailLogAnonymization:
    def test_recipient_replaced_on_matching_rows_only(self, tenant):
        """Rows where ``recipient`` was the subject's address get the
        recipient overwritten. Unrelated rows are untouched."""
        user = JasminUserFactory(email="alice@example.com")
        # Member needed so the erasure finds the row sent to the member's
        # own address — the row, not the variable, is what matters.
        MemberFactory(user=user, email="alice.member@example.com")

        # Three log rows for the subject.
        EmailLog.objects.create(
            recipient="alice@example.com",
            subject="Welcome",
            status="sent",
        )
        EmailLog.objects.create(
            recipient="alice.member@example.com",
            subject="Invoice March",
            status="sent",
        )
        EmailLog.objects.create(
            recipient="alice@example.com",
            subject="Reset link",
            status="sent",
            error="alice@example.com bounced",  # error field can echo address
        )
        # An unrelated row for someone else.
        EmailLog.objects.create(
            recipient="bob@example.com", subject="Hi Bob", status="sent"
        )

        GDPRService.anonymize_user(user)

        # All three subject-rows have the recipient anonymized.
        scrubbed = EmailLog.objects.filter(recipient="deleted@deleted.invalid")
        assert scrubbed.count() == 3
        # Subject lines tombstoned — tenant-editable templates can
        # render the person's name into the subject, so it must not
        # survive deletion. ``template`` + ``purpose`` keep the signal.
        assert all(row.subject == "Gelöscht" for row in scrubbed)
        # Error field was wiped too (it can echo the address).
        assert all(row.error == "" for row in scrubbed)
        # Unrelated Bob row is intact, subject included.
        bob_row = EmailLog.objects.get(recipient="bob@example.com")
        assert bob_row.subject == "Hi Bob"


@pytest.mark.django_db
class TestSupportTicketAnonymization:
    def _ticket(self, creator, tenant_schema, answered_by=None):
        ticket = SupportTicket.objects.create(
            tenant_schema=tenant_schema,
            subject="Question",
            creator_id=str(creator.pk),
            creator_name="Alice Example",
            creator_email="alice@example.com",
            context={"user_agent": "Firefox"},
        )
        message = SupportTicketMessage.objects.create(
            ticket=ticket,
            author_kind=AuthorKind.STAFF,
            author_id=str((answered_by or creator).pk),
            author_name="Alice Example",
            body="How does this work?",
        )
        return ticket, message

    def test_the_writers_copies_go_and_the_question_stays(self, tenant):
        alice = JasminUserFactory()
        ticket, message = self._ticket(alice, connection.schema_name)

        GDPRService.anonymize_user(alice)

        ticket.refresh_from_db()
        message.refresh_from_db()
        assert (ticket.creator_name, ticket.creator_email) == ("", "")
        assert ticket.context == {}
        assert message.author_name == ""
        assert (ticket.subject, message.body) == ("Question", "How does this work?")

    def test_a_reply_in_someone_elses_ticket_loses_its_name(self, tenant):
        alice, bob = JasminUserFactory(), JasminUserFactory()
        ticket, message = self._ticket(bob, connection.schema_name, answered_by=alice)

        GDPRService.anonymize_user(alice)

        ticket.refresh_from_db()
        message.refresh_from_db()
        assert message.author_name == ""
        assert ticket.creator_name == "Alice Example"

    def test_another_tenants_ticket_with_the_same_id_is_untouched(self, tenant):
        alice = JasminUserFactory()
        ticket, message = self._ticket(alice, "another_farm")

        GDPRService.anonymize_user(alice)

        ticket.refresh_from_db()
        message.refresh_from_db()
        assert ticket.creator_email == "alice@example.com"
        assert message.author_name == "Alice Example"


@pytest.mark.django_db
class TestJasminUserRolesAnonymization:
    """A scrubbed row that still carries ``["office"]`` is a standing privilege
    grant belonging to someone who asked to be forgotten, and every permission
    class reads this list straight off the row.

    ``member`` is the exception, and it is machine-owned rather than granted:
    ``Member.save()`` calls ``ensure_member_role``, and erasure keeps the Member
    row for referential integrity, so scrubbing the user and then the member
    re-derives it. That is the designed behaviour, not a survival — it grants
    self-scoped access to an already-anonymised profile.
    """

    PRIVILEGED = ("office", "admin", "staff", "gardener", "management")

    def test_a_staff_only_login_is_left_with_no_roles(self, tenant):
        """An ex-employee with no member profile: nothing re-derives a role,
        so the list empties."""
        user = JasminUserFactory(
            email="ex.office@example.com", roles=["office", "admin"]
        )

        GDPRService.anonymize_user(user)

        user.refresh_from_db()
        assert user.roles == []

    def test_no_privileged_role_survives_erasure_of_a_member(self, tenant):
        user = JasminUserFactory(
            email="ex.office.member@example.com",
            roles=["office", "admin", "member"],
        )
        MemberFactory(user=user)

        GDPRService.anonymize_user(user)

        user.refresh_from_db()
        assert not set(user.roles or []) & set(self.PRIVILEGED)

    def test_the_machine_owned_member_role_is_re_derived(self, tenant):
        """Pinned deliberately: ``member`` coming back is the Member row's
        doing, so a future reader does not mistake it for a failed scrub."""
        user = JasminUserFactory(roles=["office", "member"])
        MemberFactory(user=user)
        original_pk = user.pk

        GDPRService.anonymize_user(user)

        user.refresh_from_db()
        # A scrub, not a delete — the pk stays so historical FKs resolve.
        assert user.pk == original_pk
        assert user.roles == ["member"]


@pytest.mark.django_db
class TestAxesPurge:
    def test_access_attempt_records_deleted(self, tenant):
        user = JasminUserFactory(email="brute@example.com")

        AccessAttempt.objects.create(
            username="brute@example.com",
            ip_address="1.2.3.4",
            user_agent="curl/8",
            get_data="",
            post_data="",
            http_accept="*/*",
            path_info="/api/auth/login/",
            failures_since_start=3,
        )
        # An attempt by someone ELSE must stay.
        AccessAttempt.objects.create(
            username="other@example.com",
            ip_address="5.6.7.8",
            user_agent="curl/8",
            get_data="",
            post_data="",
            http_accept="*/*",
            path_info="/api/auth/login/",
            failures_since_start=1,
        )

        GDPRService.anonymize_user(user)

        assert not AccessAttempt.objects.filter(username="brute@example.com").exists()
        assert AccessAttempt.objects.filter(username="other@example.com").exists()

    def test_access_failure_log_records_deleted(self, tenant):
        user = JasminUserFactory(email="brute2@example.com")
        AccessFailureLog.objects.create(
            username="brute2@example.com",
            ip_address="1.2.3.4",
            user_agent="curl/8",
            http_accept="*/*",
            path_info="/api/auth/login/",
            locked_out=True,
        )

        GDPRService.anonymize_user(user)

        assert not AccessFailureLog.objects.filter(
            username="brute2@example.com"
        ).exists()

    def test_access_log_records_deleted(self, tenant):
        """SUCCESSFUL logins (``AccessLog``) carry the subject's email
        as ``username`` plus their IP and user-agent in plaintext, so Art. 17
        anonymization must purge them alongside the failed-login tables —
        but only the subject's rows."""
        user = JasminUserFactory(email="loginhistory@example.com")
        AccessLog.objects.create(
            username="loginhistory@example.com",
            ip_address="1.2.3.4",
            user_agent="curl/8",
            http_accept="*/*",
            path_info="/api/auth/login/",
        )
        # A successful login by someone ELSE must stay.
        AccessLog.objects.create(
            username="other@example.com",
            ip_address="5.6.7.8",
            user_agent="curl/8",
            http_accept="*/*",
            path_info="/api/auth/login/",
        )

        GDPRService.anonymize_user(user)

        assert not AccessLog.objects.filter(
            username="loginhistory@example.com"
        ).exists()
        assert AccessLog.objects.filter(username="other@example.com").exists()

    def test_axes_records_purged_case_insensitively(self, tenant):
        """An axes row and the subject's address can differ in letter-casing
        (axes lower-cases its key; an address may be stored with capitals),
        so an exact ``username__in`` purge would leave rows behind. The
        purge matches case-insensitively — a login-history record can't
        survive deletion just because of letter-casing."""
        user = JasminUserFactory(email="casey@example.com")

        AccessLog.objects.create(
            username="Casey@Example.COM",
            ip_address="1.2.3.4",
            user_agent="curl/8",
            http_accept="*/*",
            path_info="/api/auth/login/",
        )
        AccessAttempt.objects.create(
            username="CASEY@example.com",
            ip_address="1.2.3.4",
            user_agent="curl/8",
            get_data="",
            post_data="",
            http_accept="*/*",
            path_info="/api/auth/login/",
            failures_since_start=2,
        )

        GDPRService.anonymize_user(user)

        assert not AccessLog.objects.filter(
            username__iexact="casey@example.com"
        ).exists()
        assert not AccessAttempt.objects.filter(
            username__iexact="casey@example.com"
        ).exists()


@pytest.mark.django_db
class TestTransactionalAtomicity:
    def test_partial_failure_rolls_everything_back(self, tenant, monkeypatch):
        """If a helper raises mid-pipeline, the whole anonymization
        rolls back — no half-anonymized state. Otherwise a retry would
        skip the already-scrubbed parts and the rest would never run.
        """
        user = JasminUserFactory(first_name="Alice", email="alice@x.com")
        MemberFactory(user=user, first_name="Alice")

        original_user_email = user.email

        # Force the EmailLog helper to blow up. Anything written before
        # it (JasminUser, Member) must be rolled back too.
        def boom(_emails):
            raise RuntimeError("simulated failure mid-pipeline")

        monkeypatch.setattr(GDPRService, "_anonymize_email_logs", staticmethod(boom))

        with pytest.raises(RuntimeError, match="simulated failure"):
            GDPRService.anonymize_user(user)

        user.refresh_from_db()
        assert user.email == original_user_email  # NOT rewritten
        assert user.first_name == "Alice"


@pytest.mark.django_db
class TestAvatarAnonymization:
    """Anonymisation must remove the uploaded avatar FILE from storage,
    not just NULL the column (the image is a photo of the data subject)."""

    def test_avatar_file_deleted_on_anonymize(self, tenant):
        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage

        user = JasminUserFactory(email="avatar@example.com")
        MemberFactory(user=user)
        user.avatar.save("face.png", ContentFile(b"\x89PNG fake-bytes"), save=True)
        stored_name = user.avatar.name
        assert default_storage.exists(stored_name)

        GDPRService.anonymize_user(user)

        user.refresh_from_db()
        assert not user.avatar  # column cleared
        assert not default_storage.exists(stored_name)  # file gone from disk

    def test_no_avatar_is_fine(self, tenant):
        # The ``if user.avatar:`` guard makes anonymising a user with no avatar
        # a no-op rather than a crash.
        user = JasminUserFactory(email="noavatar@example.com")
        MemberFactory(user=user)
        GDPRService.anonymize_user(user)
        user.refresh_from_db()
        assert not user.avatar
