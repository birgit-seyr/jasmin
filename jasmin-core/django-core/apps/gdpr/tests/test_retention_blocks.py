"""Tests for the retention pre-flight check.

Verifies that ``GDPRService.anonymize_user`` refuses with
``RetentionPeriodActive`` (HTTP 409) when the subject still has any
of the four retention obligations:

  - active CoopShare (GenG §5)
  - active subscription (ongoing service relationship)
  - open ChargeSchedule (PLANNED / ISSUED / PARTIAL — HGB §257)
  - unpaid finalized invoice (UStG §14b)

…and that a clean staff-only user (no Member, no Reseller, no
obligations) is anonymized without complaint.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.commissioning.models import Member, MemberLoan
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    JasminUserFactory,
    MemberFactory,
    SubscriptionFactory,
)
from apps.gdpr.errors import RetentionPeriodActive
from apps.gdpr.services import GDPRService
from apps.gdpr.services.retention import RetentionBlockerCode, retention_reasons
from apps.gdpr.services.subjects import ErasureSubject
from apps.payments.constants import ChargeStatus
from apps.payments.models import ChargeSchedule


def _sunday_offset(weeks: int) -> datetime.date:
    """Return a Sunday ``weeks`` weeks from today (positive = future,
    negative = past). ``Subscription.valid_until`` has a model-level
    "must be Sunday" invariant (mirror of the Monday ``valid_from``
    rule per CLAUDE.md), so test dates can't be picked freely."""
    today = datetime.date.today()
    days_to_sunday = (6 - today.weekday()) % 7  # 6 = Sunday in weekday()
    base_sunday = today + datetime.timedelta(days=days_to_sunday)
    return base_sunday + datetime.timedelta(weeks=weeks)


def _collected_charge(subscription) -> None:
    """A settled charge: the farm collects its money through jasmin, so a planned
    charge is owed however old it is."""
    ChargeSchedule.objects.create(
        member=subscription.member,
        subscription=subscription,
        period_start=datetime.date(2025, 12, 1),
        period_end=datetime.date(2025, 12, 31),
        due_date=datetime.date(2025, 12, 31),
        expected_amount=Decimal("25.00"),
        status=ChargeStatus.PAID,
    )


@pytest.mark.django_db
class TestCheckRetentionBlocks:
    def test_clean_staff_user_has_no_blocks(self, tenant):
        """A pure staff/office user (no Member, no Reseller, no
        invoices) has nothing to retain — anonymization may proceed."""
        user = JasminUserFactory(roles=["office"])
        assert GDPRService.check_retention_blocks(user) == []

    def test_active_coop_share_blocks(self, tenant):
        """GenG §5: any OPEN (uncancelled) CoopShare on the subject's
        Member blocks anonymisation. Cancelled shares are excluded —
        their PII-free history can survive the member's deletion."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        CoopShareFactory(member=member)
        CoopShareFactory(member=member)  # two shares → count in message

        reasons = GDPRService.check_retention_blocks(user)
        assert len(reasons) == 1
        assert "2 open CoopShare(s)" in reasons[0]
        assert "GenG" in reasons[0]

    def test_cancelled_but_not_paid_back_coop_share_blocks(self, tenant):
        """A CANCELLED share that was paid and never paid back
        (``paid_back_date`` is None) still blocks anonymisation — the co-op
        still owes the ex-member their Geschäftsanteile (GenG §73 / Art.
        17(3)(b)) and must keep their identity + payout details."""
        from django.utils import timezone

        user = JasminUserFactory()
        member = MemberFactory(user=user)
        CoopShareFactory(
            member=member,
            admin_confirmed=True,
            paid_at=timezone.now(),
            cancelled_at=timezone.now(),
            paid_back_date=None,
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert any("CoopShare" in reason for reason in reasons)

    PAID = datetime.datetime(2025, 1, 13, tzinfo=datetime.UTC)
    EXIT_OVER = datetime.date(2026, 3, 31)
    EXIT_TODAY = datetime.date(2026, 4, 6)
    EXIT_AHEAD = datetime.date(2026, 12, 31)

    @pytest.mark.parametrize(
        ("rows", "count"),
        [
            ([(2, None, EXIT_OVER)], 0),
            ([(2, None, EXIT_TODAY)], 0),
            ([(2, None, EXIT_AHEAD)], 1),
            ([(3, PAID, EXIT_OVER), (2, None, EXIT_OVER)], 1),
            # Gave the paid shares away by a transfer, whose negative row nets
            # them, and left with the unpaid ones.
            ([(3, PAID, EXIT_OVER), (-3, PAID, EXIT_OVER), (2, None, EXIT_OVER)], 0),
        ],
        ids=[
            "unpaid",
            "unpaid_exit_today",
            "unpaid_exit_ahead",
            "paid_and_unpaid",
            "paid_ones_given",
        ],
    )
    def test_a_cancelled_share_nobody_paid_for_blocks_only_until_the_exit(
        self, tenant, rows, count
    ):
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        for amount, paid_at, exit_date in rows:
            CoopShareFactory(
                member=member,
                amount_of_coop_shares=amount,
                admin_confirmed=True,
                paid_at=paid_at,
                cancelled_at=timezone.now(),
                cancelled_effective_at=exit_date,
                payback_due_date=exit_date,
            )

        blockers = GDPRService.retention_blockers_for_subject(
            ErasureSubject.of_user(user)
        )

        assert blockers == (
            [{"code": "open_coop_shares", "count": count}] if count else []
        )
        assert GDPRService.retention_blockers_bulk([user]) == {user.id: blockers}

    def test_cancelled_and_paid_back_coop_share_does_not_block(self, tenant):
        """Once the share is both cancelled AND paid back, the retention
        obligation is discharged and anonymisation may proceed."""
        from django.utils import timezone

        user = JasminUserFactory()
        member = MemberFactory(user=user)
        CoopShareFactory(
            member=member,
            cancelled_at=timezone.now(),
            paid_back_date=datetime.date.today(),
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert reasons == []

    @staticmethod
    def _lender(**loan_fields):
        user = JasminUserFactory()
        loan = MemberLoan.objects.create(
            member=MemberFactory(user=user),
            amount=5000,
            interest_rate=0,
            start_date=datetime.date(2026, 1, 5),
        )
        MemberLoan.objects.filter(pk=loan.pk).update(**loan_fields)
        return user

    def test_a_loan_not_yet_paid_back_blocks(self, tenant):
        user = self._lender(admin_confirmed=True)

        blockers = GDPRService.retention_blockers_for_subject(
            ErasureSubject.of_user(user)
        )

        assert blockers == [{"code": "open_loans", "count": 1}]
        assert GDPRService.retention_blockers_bulk([user]) == {user.id: blockers}

    @pytest.mark.parametrize(
        "loan_fields",
        [
            {"admin_confirmed": True, "paid_back_date": datetime.date(2026, 3, 2)},
            {"admin_confirmed": False},
            {"admin_rejected_at": datetime.datetime(2026, 2, 2, tzinfo=datetime.UTC)},
        ],
        ids=["paid_back", "not_confirmed", "rejected"],
    )
    def test_a_loan_the_farm_does_not_owe_does_not_block(self, tenant, loan_fields):
        user = self._lender(**loan_fields)

        assert GDPRService.check_retention_blocks(user) == []
        assert GDPRService.retention_blockers_bulk([user]) == {user.id: []}

    def test_active_subscription_blocks(self, tenant):
        """An ongoing subscription (future end date) = open service contract."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        SubscriptionFactory(
            member=member, admin_confirmed=True, valid_until=_sunday_offset(26)
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert any("active subscription" in r for r in reasons)

    def test_future_dated_subscription_blocks(self, tenant):
        """A subscription ending in the future still counts as active."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        SubscriptionFactory(
            member=member,
            admin_confirmed=True,
            valid_until=_sunday_offset(4),  # ~4 weeks ahead, a Sunday
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert any("active subscription" in r for r in reasons)

    def test_past_subscription_does_not_block(self, tenant):
        """A subscription whose end date has passed is settled — does
        not block on its own. (CoopShare / invoices may still block;
        this test isolates the subscription branch.)"""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        SubscriptionFactory(
            member=member,
            admin_confirmed=True,
            valid_until=_sunday_offset(-4),  # ~4 weeks ago, a Sunday
        )

        reasons = GDPRService.check_retention_blocks(user)
        # No active-subscription reason should be present.
        assert not any("active subscription" in r for r in reasons)

    @pytest.mark.parametrize(
        "open_status", [ChargeStatus.PLANNED, ChargeStatus.ISSUED, ChargeStatus.PARTIAL]
    )
    def test_open_charge_schedule_blocks(self, tenant, open_status):
        """Each ChargeStatus that counts as owed-but-not-paid must
        block. Parametrised across all three open statuses."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        subscription = SubscriptionFactory(member=member)
        _collected_charge(subscription)
        ChargeSchedule.objects.create(
            member=member,
            subscription=subscription,
            period_start=datetime.date(2026, 1, 5),
            period_end=datetime.date(2026, 1, 31),
            due_date=datetime.date(2026, 1, 31),
            expected_amount=Decimal("25.00"),
            status=open_status,
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert any("open charge(s)" in r for r in reasons)

    @pytest.mark.parametrize("settled", [ChargeStatus.PAID, ChargeStatus.WAIVED])
    def test_settled_charge_does_not_block(self, tenant, settled):
        """PAID / WAIVED charges are settled — no block from them."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        subscription = SubscriptionFactory(member=member)
        ChargeSchedule.objects.create(
            member=member,
            subscription=subscription,
            period_start=datetime.date(2026, 1, 5),
            period_end=datetime.date(2026, 1, 31),
            due_date=datetime.date(2026, 1, 31),
            expected_amount=Decimal("25.00"),
            status=settled,
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert not any("open charge(s)" in r for r in reasons)

    def test_unconfirmed_application_does_not_block(self, tenant):
        """An application the office hasn't confirmed is no contract yet."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        SubscriptionFactory(member=member, valid_until=_sunday_offset(26))

        reasons = GDPRService.check_retention_blocks(user)
        assert not any("active subscription" in r for r in reasons)

    def test_rejected_subscription_does_not_block(self, tenant):
        """A rejection stamps the application but keeps its term, so a rejected
        applicant's ``valid_until`` is still to come."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        SubscriptionFactory(
            member=member,
            admin_rejected_at=timezone.now(),
            valid_until=_sunday_offset(26),
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert not any("active subscription" in r for r in reasons)

    def test_subscription_ended_by_a_cancellation_does_not_block(self, tenant):
        """A member exit force-ends the term at ``cancelled_effective_at`` and
        keeps the original ``valid_until``; the earlier date is the end."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        SubscriptionFactory(
            member=member,
            admin_confirmed=True,
            valid_until=_sunday_offset(26),
            cancelled_effective_at=_sunday_offset(-2),
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert not any("active subscription" in r for r in reasons)

    def test_subscription_cancelled_for_a_later_date_blocks(self, tenant):
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        SubscriptionFactory(
            member=member,
            admin_confirmed=True,
            valid_until=_sunday_offset(26),
            cancelled_effective_at=_sunday_offset(2),
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert any("active subscription" in r for r in reasons)

    def test_planned_charge_owing_nothing_does_not_block(self, tenant):
        """The planner writes a PLANNED row at 0.00 for a period without
        deliveries, and nothing ever settles it."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        subscription = SubscriptionFactory(member=member)
        ChargeSchedule.objects.create(
            member=member,
            subscription=subscription,
            period_start=datetime.date(2026, 1, 5),
            period_end=datetime.date(2026, 1, 31),
            due_date=datetime.date(2026, 1, 31),
            expected_amount=Decimal("0.00"),
            status=ChargeStatus.PLANNED,
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert not any("open charge(s)" in r for r in reasons)

    def test_planned_charge_after_the_term_ended_does_not_block(self, tenant):
        """A force-ended term leaves its later periods planned; only the
        periods within the term still owe something."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        subscription = SubscriptionFactory(
            member=member,
            admin_confirmed=True,
            cancelled_effective_at=datetime.date(2026, 1, 25),
        )
        _collected_charge(subscription)
        ChargeSchedule.objects.create(
            member=member,
            subscription=subscription,
            period_start=datetime.date(2026, 2, 2),
            period_end=datetime.date(2026, 2, 28),
            due_date=datetime.date(2026, 2, 28),
            expected_amount=Decimal("25.00"),
            status=ChargeStatus.PLANNED,
        )
        assert not any(
            "open charge(s)" in r for r in GDPRService.check_retention_blocks(user)
        )

        ChargeSchedule.objects.create(
            member=member,
            subscription=subscription,
            period_start=datetime.date(2026, 1, 5),
            period_end=datetime.date(2026, 1, 31),
            due_date=datetime.date(2026, 1, 31),
            expected_amount=Decimal("25.00"),
            status=ChargeStatus.PLANNED,
        )
        assert any(
            "open charge(s)" in r for r in GDPRService.check_retention_blocks(user)
        )

    def test_unpaid_finalized_invoice_on_linked_reseller_blocks(self, tenant):
        """UStG §14b: open finalized invoice on a Reseller linked to
        the user must block (B2B customer + member overlap case)."""
        from apps.commissioning.tests.factories import (
            InvoiceResellerFactory,
            ResellerFactory,
        )

        user = JasminUserFactory()
        reseller = ResellerFactory(linked_user=user)
        InvoiceResellerFactory(
            reseller=reseller, is_finalized=True, has_been_paid=False
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert any("unpaid finalized invoice(s)" in r for r in reasons)

    def test_paid_invoice_does_not_block(self, tenant):
        """Already-paid invoice: retention is still active for 10 years,
        but that's for a future cleanup cron — not for the
        live pre-flight check, which only refuses on OPEN obligations."""
        from apps.commissioning.tests.factories import (
            InvoiceResellerFactory,
            ResellerFactory,
        )

        user = JasminUserFactory()
        reseller = ResellerFactory(linked_user=user)
        InvoiceResellerFactory(reseller=reseller, is_finalized=True, has_been_paid=True)

        reasons = GDPRService.check_retention_blocks(user)
        assert not any("unpaid" in r for r in reasons)

    def test_a_storno_and_the_invoice_it_cancels_do_not_block(self, tenant):
        """A reseller whose only unpaid documents are a storno and the invoice
        it cancelled owes nothing, so erasure isn't refused for them."""
        from apps.commissioning.models import InvoiceReseller
        from apps.commissioning.services.delivery_note_service import (
            DeliveryNoteService,
        )
        from apps.commissioning.services.invoice_service import InvoiceService
        from apps.commissioning.tests.factories import (
            OrderContentFactory,
            OrderFactory,
            ResellerFactory,
            ShareArticleFactory,
        )

        user = JasminUserFactory()
        reseller = ResellerFactory(linked_user=user)
        order = OrderFactory(reseller=reseller)
        OrderContentFactory(
            order=order,
            share_article=ShareArticleFactory(),
            amount=Decimal("2"),
            price_per_unit=Decimal("3.00"),
            tax_rate=Decimal("7"),
        )
        delivery_note = DeliveryNoteService.create_from_order(order=order)
        DeliveryNoteService.finalize_delivery_note(delivery_note)
        invoice = InvoiceService.create_from_delivery_note(delivery_note)
        InvoiceService.finalize_invoice(invoice)
        InvoiceService.create_storno(invoice, reason="wrong amounts")
        assert (
            InvoiceReseller.objects.filter(
                reseller=reseller, is_finalized=True, has_been_paid=False
            ).count()
            == 2
        )

        assert GDPRService.check_retention_blocks(user) == []
        assert GDPRService.retention_blockers_bulk([user]) == {user.id: []}

    def test_an_unpaid_correction_does_not_block(self, tenant):
        """A correction is a credit note: nothing in it is owed."""
        from apps.commissioning.tests.factories import (
            InvoiceResellerFactory,
            ResellerFactory,
        )

        user = JasminUserFactory()
        reseller = ResellerFactory(linked_user=user)
        InvoiceResellerFactory(
            reseller=reseller,
            document_type="correction",
            is_finalized=True,
            has_been_paid=False,
        )

        assert GDPRService.check_retention_blocks(user) == []
        assert GDPRService.retention_blockers_bulk([user]) == {user.id: []}

    def test_multiple_blocks_aggregated(self, tenant):
        """When several obligations exist, all are reported so the
        admin sees the full list, not just the first failure."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        CoopShareFactory(member=member)
        SubscriptionFactory(
            member=member, admin_confirmed=True, valid_until=_sunday_offset(26)
        )

        reasons = GDPRService.check_retention_blocks(user)
        assert len(reasons) >= 2
        assert any("CoopShare" in r for r in reasons)
        assert any("subscription" in r for r in reasons)

    def test_coded_blockers_carry_each_obligation_with_its_count(self, tenant):
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        CoopShareFactory(member=member)
        CoopShareFactory(member=member)
        SubscriptionFactory(
            member=member, admin_confirmed=True, valid_until=_sunday_offset(26)
        )

        blockers = GDPRService.retention_blockers_for_subject(
            ErasureSubject.of_user(user)
        )

        assert blockers == [
            {"code": "open_coop_shares", "count": 2},
            {"code": "active_subscriptions", "count": 1},
        ]
        assert retention_reasons(blockers) == GDPRService.check_retention_blocks(user)

    @pytest.mark.parametrize(
        ("code", "sentence"),
        [
            (
                RetentionBlockerCode.OPEN_COOP_SHARES,
                "3 open CoopShare(s) (GenG §5: cancel before anonymisation)",
            ),
            (
                RetentionBlockerCode.OPEN_LOANS,
                "3 member loan(s) not yet paid back "
                "— the lender's name and bank details are needed to repay",
            ),
            (
                RetentionBlockerCode.ACTIVE_SUBSCRIPTIONS,
                "3 active subscription(s) "
                "— deletion would orphan an ongoing service contract",
            ),
            (
                RetentionBlockerCode.OPEN_CHARGES,
                "3 open charge(s) (PLANNED / ISSUED / PARTIAL) — HGB §257",
            ),
            (
                RetentionBlockerCode.UNPAID_INVOICES,
                "3 unpaid finalized invoice(s) "
                "(UStG §14b: 10-year retention from issue date)",
            ),
        ],
    )
    def test_each_code_keeps_its_english_sentence(self, code, sentence):
        """The string lists keep this wording: older browser tabs show it as
        it is."""
        assert retention_reasons([{"code": code, "count": 3}]) == [sentence]


@pytest.mark.django_db
class TestAnonymizeUserRefusal:
    def test_anonymize_raises_when_blocks_exist(self, tenant):
        """``anonymize_user`` calls ``check_retention_blocks`` first
        and raises ``RetentionPeriodActive`` (→ HTTP 409) if any
        block is present. The JasminUser row must be UNCHANGED after
        the refusal."""
        user = JasminUserFactory(first_name="Alice", last_name="Bob")
        member = MemberFactory(user=user)
        CoopShareFactory(member=member)

        with pytest.raises(RetentionPeriodActive) as exc_info:
            GDPRService.anonymize_user(user)

        # Error carries the per-reason details for the frontend.
        assert "CoopShare" in str(exc_info.value)
        assert "reasons" in exc_info.value.details
        assert len(exc_info.value.details["reasons"]) >= 1
        assert exc_info.value.details["blocker_codes"] == [
            {"code": "open_coop_shares", "count": 1}
        ]

        # Critically: the user row was NOT mutated by the failed call.
        user.refresh_from_db()
        assert user.first_name == "Alice"
        assert user.last_name == "Bob"

    def test_anonymize_proceeds_for_clean_user(self, tenant):
        """No retention obligations → anonymization runs as before."""
        user = JasminUserFactory(
            first_name="Charlie",
            last_name="Doe",
            email="charlie@example.com",
        )
        GDPRService.anonymize_user(user)

        user.refresh_from_db()
        assert user.first_name == "Gelöscht"
        assert user.last_name == "Gelöscht"
        assert user.email == f"deleted_{user.pk}@deleted.invalid"

    def test_a_departed_member_who_never_paid_is_anonymized(self, tenant):
        """The confirmed share stays as equity history."""
        exit_date = datetime.date(2026, 3, 31)
        cancelled = {
            "cancelled_at": timezone.now(),
            "cancelled_effective_at": exit_date,
        }
        user = JasminUserFactory(first_name="Dora")
        member = MemberFactory(
            user=user, entry_date=datetime.date(2025, 1, 13), **cancelled
        )
        share = CoopShareFactory(
            member=member,
            admin_confirmed=True,
            paid_at=None,
            payback_due_date=exit_date,
            **cancelled,
        )

        GDPRService.anonymize_user(user)

        user.refresh_from_db()
        assert user.first_name == "Gelöscht"
        share.refresh_from_db()
        assert share.cancelled_effective_at == exit_date

    def test_anonymize_proceeds_after_obligations_settled(self, tenant):
        """A previously-blocked user becomes deletable once the
        obligations are cleared (CoopShare deleted, charge paid, etc.).
        This is the path the admin takes when a member has properly
        exited the cooperative."""
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        share = CoopShareFactory(member=member)

        # Pre-condition: blocked.
        assert GDPRService.check_retention_blocks(user)

        # Settle: remove the share (in real life, the cooperative
        # would record an exit + transfer; here we just delete to
        # simulate the post-exit + post-retention state).
        share.delete()
        assert Member.objects.filter(pk=member.pk).exists()  # member stays

        # Now anonymization succeeds.
        GDPRService.anonymize_user(user)
        user.refresh_from_db()
        assert user.first_name == "Gelöscht"


@pytest.mark.django_db
class TestCheckRetentionBlocksBulk:
    """The office GDPR pending-deletions inbox computes blockers for every
    pending request via ``retention_blockers_bulk``. It must run a
    CONSTANT number of queries regardless of how many users are checked (one
    grouped COUNT per obligation), not ~5 per user, and must agree with the
    single-user path."""

    @staticmethod
    def _user_with_open_coop_share():
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        CoopShareFactory(member=member)  # one open share → a real blocker
        return user

    def test_query_count_constant_in_user_count(self, tenant):
        small = [self._user_with_open_coop_share() for _ in range(2)]
        with CaptureQueriesContext(connection) as ctx_small:
            res_small = GDPRService.retention_blockers_bulk(small)

        large = [self._user_with_open_coop_share() for _ in range(5)]
        with CaptureQueriesContext(connection) as ctx_large:
            res_large = GDPRService.retention_blockers_bulk(large)

        # Non-vacuity: every user really has a blocker, so the counts ran.
        assert all(res_small[u.id] for u in small)
        assert all(res_large[u.id] for u in large)

        # django-tenants pins the schema with a ``SET search_path`` before
        # each statement; those aren't the work being bounded, so count only
        # the real SELECTs.
        def _selects(ctx):
            return [
                query
                for query in ctx.captured_queries
                if not query["sql"].lstrip().upper().startswith("SET ")
            ]

        small_selects = _selects(ctx_small)
        large_selects = _selects(ctx_large)

        # Constant query count — no per-user N+1 (one grouped COUNT per
        # obligation regardless of user count).
        assert len(small_selects) == len(large_selects)
        # Member lookup, two for the coop shares, one each for loans, for
        # subscriptions, for whether the farm bills here, for charges and for
        # invoices.
        assert len(large_selects) <= 8

    def test_bulk_agrees_with_single_user_on_what_no_longer_blocks(self, tenant):
        rejected = JasminUserFactory()
        rejected_member = MemberFactory(user=rejected)
        rejected_subscription = SubscriptionFactory(
            member=rejected_member,
            admin_rejected_at=timezone.now(),
            valid_until=_sunday_offset(26),
        )
        nothing_owed = JasminUserFactory()
        nothing_owed_member = MemberFactory(user=nothing_owed)
        # Same variation and station day: the factory would otherwise create a
        # second, overlapping set of them.
        ChargeSchedule.objects.create(
            member=nothing_owed_member,
            subscription=SubscriptionFactory(
                member=nothing_owed_member,
                share_type_variation=rejected_subscription.share_type_variation,
                default_delivery_station_day=(
                    rejected_subscription.default_delivery_station_day
                ),
            ),
            period_start=datetime.date(2026, 1, 5),
            period_end=datetime.date(2026, 1, 31),
            due_date=datetime.date(2026, 1, 31),
            expected_amount=Decimal("0.00"),
            status=ChargeStatus.PLANNED,
        )

        bulk = GDPRService.retention_blockers_bulk([rejected, nothing_owed])
        for user in (rejected, nothing_owed):
            assert bulk[user.id] == GDPRService.check_retention_blocks(user) == []

    def test_bulk_agrees_with_single_user(self, tenant):
        user = JasminUserFactory()
        member = MemberFactory(user=user)
        CoopShareFactory(member=member)
        SubscriptionFactory(
            member=member, admin_confirmed=True, valid_until=_sunday_offset(26)
        )

        single = GDPRService.retention_blockers_for_subject(
            ErasureSubject.of_user(user)
        )
        bulk = GDPRService.retention_blockers_bulk([user])[user.id]
        assert bulk == single
        assert len(bulk) >= 2  # coop + subscription
