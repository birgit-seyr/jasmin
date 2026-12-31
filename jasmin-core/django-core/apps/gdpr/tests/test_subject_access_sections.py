"""The Art. 15 bundle's sections for the records around a subject: delivery
notes, purchases from a supplier, offer and reminder mails, support tickets,
and the fields of a member and a deletion request that name a moment or an
address."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from django.db import connection
from django.utils import timezone

from apps.commissioning.models import OfferSending, ReminderSending
from apps.commissioning.tests.factories import (
    DeliveryNoteResellerFactory,
    InvoiceResellerFactory,
    JasminUserFactory,
    MemberFactory,
    OfferGroupFactory,
    OrderFactory,
    PurchaseFactory,
    ResellerFactory,
)
from apps.gdpr.models import DeletionRequestChannel
from apps.gdpr.serializers import SubjectAccessBundleSerializer
from apps.gdpr.services import GDPRService
from apps.gdpr.services.subjects import ErasureSubject
from apps.shared.support.models import (
    AuthorKind,
    SupportTicket,
    SupportTicketMessage,
)


def _customer():
    user = JasminUserFactory(roles=["customer"])
    return user, ResellerFactory(linked_user=user)


@pytest.mark.django_db
class TestMemberMoments:
    def test_the_member_block_names_withdrawal_paper_trial_and_rejection(self, tenant):
        user = JasminUserFactory(roles=["member"])
        now = timezone.now()
        MemberFactory(
            user=user,
            consent_withdrawn_at=now,
            membership_paper_received_at=datetime.date(2026, 3, 2),
            admin_rejected_at=now,
        )

        member = GDPRService.get_subject_access_bundle(user)["member"]

        assert member["consent_withdrawn_at"] == now
        assert member["membership_paper_received_at"] == datetime.date(2026, 3, 2)
        assert member["admin_rejected_at"] == now
        assert member["trial_converted_at"] is None


@pytest.mark.django_db
class TestDeletionRequestAddresses:
    def test_a_request_the_subject_filed_carries_their_addresses(self, tenant):
        user = JasminUserFactory(roles=["member"], email="alice@example.com")
        request = GDPRService.request_deletion(user, requested_ip="203.0.113.7")
        request.email_confirmed_ip = "203.0.113.8"
        request.save(update_fields=["email_confirmed_ip"])

        (row,) = GDPRService.get_subject_access_bundle(user)["deletion_requests"]

        assert row["channel"] == DeletionRequestChannel.SELF_SERVICE
        assert row["requested_ip"] == "203.0.113.7"
        assert row["email_confirmed_ip"] == "203.0.113.8"

    def test_a_request_the_office_recorded_keeps_the_office_s_address(self, tenant):
        user = JasminUserFactory(roles=["member"], email="alice@example.com")
        request = GDPRService.request_deletion(user, requested_ip="198.51.100.4")
        request.channel = DeletionRequestChannel.IN_PERSON
        request.save(update_fields=["channel"])

        (row,) = GDPRService.get_subject_access_bundle(user)["deletion_requests"]

        assert row["channel"] == DeletionRequestChannel.IN_PERSON
        assert row["requested_ip"] is None


@pytest.mark.django_db
class TestResellerDocumentSections:
    def test_delivery_notes_are_listed_with_their_order(self, tenant):
        user, reseller = _customer()
        order = OrderFactory(reseller=reseller)
        delivery_note = DeliveryNoteResellerFactory(
            order=order, date=datetime.date(2026, 4, 8)
        )
        DeliveryNoteResellerFactory()

        (row,) = GDPRService.get_subject_access_bundle(user)["reseller_delivery_notes"]

        assert row["id"] == str(delivery_note.pk)
        assert row["order"] == order.display_number
        assert row["date"] == datetime.date(2026, 4, 8)
        assert row["file"] is None
        assert row["is_finalized"] is False

    def test_purchases_from_the_subject_are_listed(self, tenant):
        user, reseller = _customer()
        purchase = PurchaseFactory(
            seller=reseller,
            day_number=1,
            amount=Decimal("12.50"),
            price_per_unit=Decimal("2.40"),
            note="second quality",
        )
        PurchaseFactory(seller=ResellerFactory(), day_number=1)
        PurchaseFactory(seller=None, day_number=1)

        (row,) = GDPRService.get_subject_access_bundle(user)["supplier_purchases"]

        assert row["id"] == str(purchase.pk)
        assert row["share_article"] == purchase.share_article.name
        assert row["amount"] == Decimal("12.50")
        assert row["price_per_unit"] == Decimal("2.40")
        assert row["note"] == "second quality"

    def test_offer_mails_are_listed_by_group_and_week(self, tenant):
        user, reseller = _customer()
        named = OfferGroupFactory(name="Restaurants")
        unnamed = OfferGroupFactory(name=None, number=4711)
        OfferSending.objects.create(
            offer_group=named, year=2026, delivery_week=15, reseller=reseller
        )
        OfferSending.objects.create(
            offer_group=unnamed, year=2026, delivery_week=14, reseller=reseller
        )
        OfferSending.objects.create(
            offer_group=named, year=2026, delivery_week=15, reseller=ResellerFactory()
        )

        rows = GDPRService.get_subject_access_bundle(user)["offer_sendings"]

        assert [(row["offer_group"], row["delivery_week"]) for row in rows] == [
            ("Restaurants", 15),
            ("4711", 14),
        ]
        assert rows[0]["sent_at"] is not None

    def test_reminders_name_their_invoice_or_none(self, tenant):
        user, reseller = _customer()
        invoice = InvoiceResellerFactory(reseller=reseller)
        ReminderSending.objects.create(
            reseller=reseller, invoice=invoice, sent_on=datetime.date(2026, 4, 3)
        )
        ReminderSending.objects.create(
            reseller=reseller, invoice=None, sent_on=datetime.date(2026, 3, 2)
        )
        ReminderSending.objects.create(
            reseller=ResellerFactory(), sent_on=datetime.date(2026, 4, 3)
        )

        rows = GDPRService.get_subject_access_bundle(user)["reminder_sendings"]

        assert [(row["invoice"], row["sent_on"]) for row in rows] == [
            (invoice.display_number, datetime.date(2026, 4, 3)),
            (None, datetime.date(2026, 3, 2)),
        ]

    def test_a_member_has_none_of_them(self, tenant):
        user = JasminUserFactory(roles=["member"])
        MemberFactory(user=user)

        bundle = GDPRService.get_subject_access_bundle(user)

        assert bundle["reseller_delivery_notes"] == []
        assert bundle["supplier_purchases"] == []
        assert bundle["offer_sendings"] == []
        assert bundle["reminder_sendings"] == []


@pytest.mark.django_db
class TestSupportTicketsSection:
    def _ticket(self, creator, *, tenant_schema=None, subject="Question"):
        return SupportTicket.objects.create(
            tenant_schema=tenant_schema or connection.schema_name,
            subject=subject,
            creator_id=str(creator.pk),
            creator_name="Creator Name",
            creator_email="creator@example.com",
            creator_roles=["office"],
            context={"user_agent": "Firefox"},
        )

    def _message(self, ticket, author=None, body="How does this work?"):
        return SupportTicketMessage.objects.create(
            ticket=ticket,
            author_kind=AuthorKind.STAFF if author else AuthorKind.SUPER_ADMIN,
            author_id=str(author.pk) if author else "operator-1",
            author_name="Somebody",
            body=body,
        )

    def test_a_ticket_the_subject_opened_comes_with_its_whole_thread(self, tenant):
        alice = JasminUserFactory(roles=["office"])
        ticket = self._ticket(alice)
        self._message(ticket, alice, body="How does this work?")
        self._message(ticket, None, body="Like this.")

        (row,) = GDPRService.get_subject_access_bundle(alice)["support_tickets"]

        assert row["id"] == str(ticket.pk)
        assert row["opened_by_subject"] is True
        assert row["subject"] == "Question"
        assert row["creator_email"] == "creator@example.com"
        assert row["client_context"] == {"user_agent": "Firefox"}
        assert [
            (message["written_by_subject"], message["body"])
            for message in row["messages"]
        ] == [(True, "How does this work?"), (False, "Like this.")]
        assert all("author_name" not in message for message in row["messages"])

    def test_a_colleague_s_ticket_shows_only_what_the_subject_wrote(self, tenant):
        alice = JasminUserFactory(roles=["office"])
        bob = JasminUserFactory(roles=["office"])
        ticket = self._ticket(bob, subject="Bob's question")
        self._message(ticket, bob, body="Bob asks.")
        self._message(ticket, alice, body="Alice adds.")
        self._message(ticket, None, body="The operator answers.")

        (row,) = GDPRService.get_subject_access_bundle(alice)["support_tickets"]

        assert row["opened_by_subject"] is False
        assert row["subject"] == ""
        assert row["creator_name"] == ""
        assert row["creator_email"] == ""
        assert row["creator_roles"] == []
        assert row["client_context"] == {}
        assert [message["body"] for message in row["messages"]] == ["Alice adds."]

    def test_other_tickets_and_other_tenants_stay_out(self, tenant):
        alice = JasminUserFactory(roles=["office"])
        bob = JasminUserFactory(roles=["office"])
        self._message(self._ticket(bob), bob)
        elsewhere = self._ticket(alice, tenant_schema="another_farm")
        self._message(elsewhere, alice)

        assert GDPRService.get_subject_access_bundle(alice)["support_tickets"] == []

    def test_a_subject_without_a_login_has_none(self, tenant):
        member = MemberFactory(user=None)

        bundle = GDPRService.get_subject_access_bundle_for(
            ErasureSubject.of_member(member)
        )

        assert bundle["support_tickets"] == []


@pytest.mark.django_db
class TestSectionsThroughTheSerializer:
    def test_every_new_section_serializes(self, tenant):
        """A customer who also supplies the farm and wrote to support: each
        section has a row, and the serializer takes all of them."""
        user, reseller = _customer()
        DeliveryNoteResellerFactory(order=OrderFactory(reseller=reseller))
        PurchaseFactory(seller=reseller, day_number=1, amount=Decimal("3.00"))
        OfferSending.objects.create(
            offer_group=OfferGroupFactory(),
            year=2026,
            delivery_week=15,
            reseller=reseller,
        )
        ReminderSending.objects.create(
            reseller=reseller, sent_on=datetime.date(2026, 4, 3)
        )
        ticket = SupportTicket.objects.create(
            tenant_schema=connection.schema_name,
            subject="Question",
            creator_id=str(user.pk),
        )
        SupportTicketMessage.objects.create(
            ticket=ticket,
            author_kind=AuthorKind.STAFF,
            author_id=str(user.pk),
            body="Hello",
        )
        GDPRService.request_deletion(user, requested_ip="203.0.113.7")

        bundle = GDPRService.get_subject_access_bundle(user)
        body = SubjectAccessBundleSerializer(bundle).data

        assert body["format_version"] == 8
        assert body["supplier_purchases"][0]["amount"] == "3.00"
        assert body["reseller_delivery_notes"][0]["order"]
        assert body["offer_sendings"][0]["delivery_week"] == 15
        assert body["reminder_sendings"][0]["sent_on"] == "2026-04-03"
        assert body["support_tickets"][0]["messages"][0]["body"] == "Hello"
        assert body["deletion_requests"][0]["requested_ip"] == "203.0.113.7"
