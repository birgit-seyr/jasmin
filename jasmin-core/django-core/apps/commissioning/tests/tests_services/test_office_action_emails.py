"""The emails that follow an office action: a cancelled subscription, confirmed
and repaid coop shares, and the receipt of a paid reseller invoice."""

from __future__ import annotations

import datetime
from unittest.mock import patch

import pytest
import time_machine
from django.test import TestCase
from django.urls import reverse
from rest_framework import status

from apps.commissioning.models import CoopShare, Reseller, Subscription
from apps.commissioning.services import InvoiceService
from apps.commissioning.services.member_cancellation import (
    cancel_member_with_coop_shares,
)
from apps.commissioning.services.payment_receipts import send_payment_receipts
from apps.commissioning.services.subscription_service import SubscriptionService
from apps.commissioning.tasks import run_payment_receipt_send
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    DeliveryStationDayFactory,
    JasminUserFactory,
    MemberFactory,
    PaymentCycleFactory,
    ResellerFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)
from apps.commissioning.tests.tests_services.test_invoice_service import (
    _finalized_delivery_note,
)

_SEND = "apps.shared.tenants.email_service.EmailService.send_email"
_PAID_URL = reverse("bulk_set_to_paid_documents")

LAST_DAY = datetime.date(2026, 4, 12)


@pytest.fixture(autouse=True)
def _frozen_clock():
    # A Monday; the subscriptions below start the week after.
    with time_machine.travel(datetime.datetime(2026, 3, 30, 12, 0), tick=False):
        yield


def _sent(send, slug: str) -> list[dict]:
    """The contexts of the emails sent with ``slug``."""
    return [
        call.kwargs["context"]
        for call in send.call_args_list
        if call.kwargs["slug"] == slug
    ]


@pytest.mark.django_db
class TestSubscriptionCancelled:
    SLUG = "commissioning.subscription_cancelled"

    @pytest.fixture
    def station_day(self, tenant):
        return DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=2)
        )

    def _confirmed(self, member, station_day, *, additional=False) -> Subscription:
        share_type = ShareTypeFactory(
            share_option="HONEY_SHARE" if additional else "HARVEST_SHARE",
            is_additional_share_type=additional,
        )
        subscription = SubscriptionService().create_bare_subscription(
            {
                "member": member.pk,
                "share_type_variation": ShareTypeVariationFactory(
                    share_type=share_type
                ).pk,
                "valid_from": datetime.date(2026, 4, 6),
                "valid_until": datetime.date(2026, 5, 31),
                "quantity": 1,
                "payment_cycle": PaymentCycleFactory(),
                "default_delivery_station_day": station_day,
            }
        )
        subscription.confirm(admin_user=JasminUserFactory(), save=True)
        return subscription

    def _renewed(self, subscription) -> Subscription:
        """The confirmed renewal of ``subscription``."""
        renewal = SubscriptionFactory(
            member=subscription.member,
            share_type_variation=subscription.share_type_variation,
            default_delivery_station_day=subscription.default_delivery_station_day,
            previous_subscription=subscription,
            valid_from=datetime.date(2026, 6, 1),
            valid_until=datetime.date(2026, 7, 26),
        )
        renewal.confirm(admin_user=JasminUserFactory(), save=True)
        return renewal

    def _cancel(self, api_client, subscription, **fields):
        with (
            patch(_SEND, return_value=True) as send,
            TestCase.captureOnCommitCallbacks(execute=True),
        ):
            response = api_client.post(
                reverse("abos-cancel", args=[subscription.pk]),
                {"effective_at": LAST_DAY.isoformat(), **fields},
                format="json",
            )
        assert response.status_code == status.HTTP_200_OK, response.data
        return _sent(send, self.SLUG)

    def test_one_email_names_the_additional_shares_that_end_with_it(
        self, api_client, station_day
    ):
        member = MemberFactory()
        base = self._confirmed(member, station_day)
        additional = self._confirmed(member, station_day, additional=True)

        [context] = self._cancel(api_client, base)

        base_name = base.share_type_variation.share_type.name or ""
        additional_name = additional.share_type_variation.share_type.name or ""
        assert context["share_type_name"] == base_name
        assert "12" in context["cancelled_effective_at"]
        assert context["ended_with_it"].startswith(additional_name)
        assert context["cancelled_effective_at"] in context["ended_with_it"]

    def test_an_additional_share_ending_alone_names_nothing_else(
        self, api_client, station_day
    ):
        member = MemberFactory()
        self._confirmed(member, station_day)
        additional = self._confirmed(member, station_day, additional=True)

        [context] = self._cancel(api_client, additional)

        assert context["ended_with_it"] == ""

    def test_an_additional_share_and_its_renewal_are_named_once(
        self, api_client, station_day
    ):
        member = MemberFactory()
        base = self._confirmed(member, station_day)
        additional = self._confirmed(member, station_day, additional=True)
        self._renewed(base)
        renewal = self._renewed(additional)

        [context] = self._cancel(api_client, base, cancel_renewal=True)

        renewal.refresh_from_db()
        assert renewal.cancelled_at is not None
        name = additional.share_type_variation.share_type.name
        assert context["ended_with_it"] == (
            f"{name} ({context['cancelled_effective_at']})"
        )

    def test_the_renewal_of_an_additional_share_ending_alone_is_not_named(
        self, api_client, station_day
    ):
        member = MemberFactory()
        base = self._confirmed(member, station_day)
        additional = self._confirmed(member, station_day, additional=True)
        self._renewed(base)
        renewal = self._renewed(additional)

        [context] = self._cancel(api_client, additional, cancel_renewal=True)

        renewal.refresh_from_db()
        assert renewal.cancelled_at is not None
        assert context["ended_with_it"] == ""

    def test_cancelling_again_sends_nothing(self, api_client, station_day):
        subscription = self._confirmed(MemberFactory(), station_day)
        self._cancel(api_client, subscription)

        assert self._cancel(api_client, subscription) == []

    def test_a_member_without_an_address_gets_nothing(self, api_client, station_day):
        subscription = self._confirmed(MemberFactory(email=None), station_day)

        assert self._cancel(api_client, subscription) == []

    def test_a_member_exit_sends_no_subscription_email(self, station_day):
        member = MemberFactory(admin_confirmed=True)
        subscription = self._confirmed(member, station_day)

        with (
            patch(_SEND, return_value=True) as send,
            TestCase.captureOnCommitCallbacks(execute=True),
        ):
            cancel_member_with_coop_shares(
                member,
                cancelled_by=JasminUserFactory(),
                cancelled_effective_at=LAST_DAY,
                force=True,
            )

        subscription.refresh_from_db()
        assert subscription.cancelled_at is not None
        assert _sent(send, self.SLUG) == []


@pytest.mark.django_db
class TestCoopShareEmails:
    CONFIRMED = "commissioning.coop_shares_confirmed"
    REPAID = "commissioning.coop_shares_repaid"

    def _request(self, call):
        with (
            patch(_SEND, return_value=True) as send,
            TestCase.captureOnCommitCallbacks(execute=True),
        ):
            response = call()
        assert response.status_code < 300, response.data
        return send

    def _confirm(self, api_client, share: CoopShare):
        return self._request(
            lambda: api_client.post(reverse("coop_shares-confirm", args=[share.pk]))
        )

    def test_confirming_further_shares_tells_the_member(self, api_client, tenant):
        share = CoopShareFactory(
            member=MemberFactory(admin_confirmed=True), amount_of_coop_shares=3
        )

        [context] = _sent(self._confirm(api_client, share), self.CONFIRMED)

        assert context["amount_of_coop_shares"] == "3"
        assert "300" in context["total_value"]

    def test_confirming_again_is_refused_and_sends_nothing(self, api_client, tenant):
        share = CoopShareFactory(member=MemberFactory(admin_confirmed=True))
        self._confirm(api_client, share)

        with (
            patch(_SEND, return_value=True) as send,
            TestCase.captureOnCommitCallbacks(execute=True),
        ):
            response = api_client.post(reverse("coop_shares-confirm", args=[share.pk]))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["code"] == "coop_share.not_pending"
        assert _sent(send, self.CONFIRMED) == []

    @pytest.mark.parametrize(
        "member_fields",
        [
            pytest.param({"admin_confirmed": False}, id="applicant"),
            pytest.param({"admin_confirmed": True, "is_trial": True}, id="trial"),
        ],
    )
    def test_a_member_admitted_or_converted_by_it_gets_no_second_email(
        self, api_client, tenant, member_fields
    ):
        share = CoopShareFactory(member=MemberFactory(**member_fields))

        assert _sent(self._confirm(api_client, share), self.CONFIRMED) == []

    def test_shares_the_office_adds_are_confirmed_by_email(self, api_client, tenant):
        member = MemberFactory(admin_confirmed=True)

        send = self._request(
            lambda: api_client.post(
                reverse("coop_shares-list"),
                {
                    "member": member.pk,
                    "amount_of_coop_shares": "2",
                    "value_one_coop_share": 100,
                },
                format="json",
            )
        )

        assert len(_sent(send, self.CONFIRMED)) == 1

    def test_only_the_first_payback_date_sends_the_repaid_email(
        self, api_client, tenant
    ):
        share = CoopShareFactory(
            member=MemberFactory(admin_confirmed=True), admin_confirmed=True
        )

        def enter(day):
            return self._request(
                lambda: api_client.patch(
                    reverse("coop_shares-detail", args=[share.pk]),
                    {"paid_back_date": day},
                    format="json",
                )
            )

        assert len(_sent(enter("2026-03-02"), self.REPAID)) == 1
        assert _sent(enter("2026-03-09"), self.REPAID) == []


@pytest.mark.django_db
class TestPaymentReceipts:
    SLUG = "commissioning.invoice_paid"

    def _summary_invoice(self, tenant, *, invoice_email="shop@example.org"):
        """A finalized invoice over two orders, and those orders' ids."""
        reseller = ResellerFactory()
        Reseller.objects.filter(pk=reseller.pk).update(invoice_email=invoice_email)
        notes = [
            _finalized_delivery_note(tenant, reseller=reseller, delivery_week=week)
            for week in (15, 16)
        ]
        invoice = InvoiceService.create_summary_invoice_from_delivery_notes(notes)
        invoice.finalize(user=JasminUserFactory())
        return invoice, [note.order_id for note in notes]

    def _mark(self, api_client, order_ids, *, undo=False):
        """The background sends the request queued."""
        with (
            patch("apps.commissioning.tasks.run_payment_receipt_send") as run_receipts,
            TestCase.captureOnCommitCallbacks(execute=True),
        ):
            response = api_client.post(
                f"{_PAID_URL}?undo=true" if undo else _PAID_URL,
                {"ids": order_ids, "model": "invoice"},
                format="json",
            )
        assert response.status_code == status.HTTP_200_OK, response.data
        return run_receipts.call_args_list

    def test_an_invoice_over_several_orders_queues_one_receipt(
        self, api_client, tenant
    ):
        invoice, order_ids = self._summary_invoice(tenant)

        [queued] = self._mark(api_client, order_ids)

        assert queued.kwargs == {
            "schema_name": tenant.schema_name,
            "invoice_ids": [invoice.pk],
        }

    def test_a_receipt_that_cannot_be_queued_leaves_the_invoice_paid(
        self, api_client, tenant
    ):
        invoice, order_ids = self._summary_invoice(tenant)

        with (
            patch(
                "apps.commissioning.tasks.run_payment_receipt_send",
                side_effect=ConnectionError("queue down"),
            ) as run_receipts,
            TestCase.captureOnCommitCallbacks(execute=True),
        ):
            response = api_client.post(
                _PAID_URL, {"ids": order_ids, "model": "invoice"}, format="json"
            )

        run_receipts.assert_called_once()
        assert response.status_code == status.HTTP_200_OK, response.data
        assert "remaining_receipt_ids" not in response.data
        invoice.refresh_from_db()
        assert invoice.has_been_paid is True

    def test_undoing_a_payment_queues_nothing(self, api_client, tenant):
        _invoice, order_ids = self._summary_invoice(tenant)
        self._mark(api_client, order_ids)

        assert self._mark(api_client, order_ids, undo=True) == []

    def test_the_task_emails_the_receipt(self, tenant):
        invoice, _order_ids = self._summary_invoice(tenant)
        invoice.mark_as_paid()

        with patch(_SEND, return_value=True) as send:
            run_payment_receipt_send.call_local(
                schema_name=tenant.schema_name, invoice_ids=[invoice.pk]
            )

        [context] = _sent(send, self.SLUG)
        assert context["invoice"]["number"] == invoice.full_number
        assert context["reseller"]["name"]
        assert send.call_args.kwargs["to_emails"] == ["shop@example.org"]

    def test_a_payment_undone_before_the_send_gets_no_receipt(self, tenant):
        invoice, _order_ids = self._summary_invoice(tenant)
        invoice.mark_as_paid()
        invoice.mark_as_unpaid()

        with patch(_SEND, return_value=True) as send:
            outcome = send_payment_receipts([invoice.pk])

        send.assert_not_called()
        assert outcome == {
            "total_processed": 0,
            "successful": 0,
            "failed": 0,
            "results": [],
            "errors": [],
        }

    def test_a_reseller_without_an_invoice_address_gets_no_receipt(self, tenant):
        invoice, _order_ids = self._summary_invoice(tenant, invoice_email="")
        invoice.mark_as_paid()

        with patch(_SEND, return_value=True) as send:
            outcome = send_payment_receipts([invoice.pk])

        send.assert_not_called()
        assert (outcome["successful"], outcome["failed"]) == (0, 1)
        (row,) = outcome["errors"]
        assert row["invoice_id"] == str(invoice.pk)
        assert row["error_code"] == "no_email_address"

    def test_a_receipt_that_breaks_does_not_stop_the_others(self, tenant):
        invoices = [self._summary_invoice(tenant)[0] for _ in range(2)]
        for invoice in invoices:
            invoice.mark_as_paid()

        with (
            patch(
                "apps.commissioning.services.payment_receipts.tenant_name",
                side_effect=[ValueError("no name"), "Hof"],
            ),
            patch(_SEND, return_value=True) as send,
        ):
            outcome = send_payment_receipts([invoice.pk for invoice in invoices])

        send.assert_called_once()
        assert (outcome["successful"], outcome["failed"]) == (1, 1)
        assert outcome["errors"][0]["error_code"] == "not_sent_check_log"
