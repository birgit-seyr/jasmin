"""Retention pre-flight checks — Art. 17(3)(b) blockers for anonymization."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, TypedDict

from dateutil.relativedelta import relativedelta
from django.db import models
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from apps.commissioning.models import CoopShare, InvoiceReseller, Member, MemberLoan
from apps.commissioning.models.choices import DocumentType
from apps.commissioning.services.subscription_term import (
    subscriptions_running_on,
)
from apps.payments.constants import ChargeStatus
from apps.payments.models import ChargeSchedule
from apps.shared.retention import APPLICANT_RETENTION_MONTHS

from .subjects import ErasureSubject

if TYPE_CHECKING:
    # Type-only: the runtime path uses ``get_user_model()``, so this module
    # also works under a host project with a different ``AUTH_USER_MODEL``.
    from apps.accounts.models import JasminUser

    # ``GDPRService`` is assembled in the package ``__init__`` and bound into
    # this module's namespace there. Method bodies must resolve it at call
    # time through the ASSEMBLED class so monkeypatched attributes on
    # ``GDPRService`` are honoured.
    from . import GDPRService


class RetentionBlockerCode(models.TextChoices):
    """An obligation that still needs a subject's personal data (Art. 17(3)(b))."""

    OPEN_COOP_SHARES = "open_coop_shares", "Open coop shares"
    OPEN_LOANS = "open_loans", "Open loans"
    ACTIVE_SUBSCRIPTIONS = "active_subscriptions", "Active subscriptions"
    OPEN_CHARGES = "open_charges", "Open charges"
    UNPAID_INVOICES = "unpaid_invoices", "Unpaid invoices"


class RetentionBlocker(TypedDict):
    """One obligation blocking an erasure, with how many records hold it."""

    code: RetentionBlockerCode
    count: int


_REASON_TEMPLATES: dict[str, str] = {
    RetentionBlockerCode.OPEN_COOP_SHARES: (
        "{count} open CoopShare(s) (GenG §5: cancel before anonymisation)"
    ),
    RetentionBlockerCode.OPEN_LOANS: (
        "{count} member loan(s) not yet paid back "
        "— the lender's name and bank details are needed to repay"
    ),
    RetentionBlockerCode.ACTIVE_SUBSCRIPTIONS: (
        "{count} active subscription(s) "
        "— deletion would orphan an ongoing service contract"
    ),
    RetentionBlockerCode.OPEN_CHARGES: (
        "{count} open charge(s) (PLANNED / ISSUED / PARTIAL) — HGB §257"
    ),
    RetentionBlockerCode.UNPAID_INVOICES: (
        "{count} unpaid finalized invoice(s) "
        "(UStG §14b: 10-year retention from issue date)"
    ),
}


def retention_reasons(blockers: Iterable[RetentionBlocker]) -> list[str]:
    """One English sentence per blocker: the text of the error message and of
    the string lists the API carries beside the coded ones. No PII; safe to
    log."""
    return [
        _REASON_TEMPLATES[blocker["code"]].format(count=blocker["count"])
        for blocker in blockers
    ]


def bills_through_jasmin() -> bool:
    """Whether the farm has ever collected or settled a charge here. Charges are
    planned for every farm, also for one that collects its money elsewhere."""
    return ChargeSchedule.objects.filter(
        ~Q(status=ChargeStatus.PLANNED) | Q(billing_run__isnull=False)
    ).exists()


def _owed_charges() -> Q:
    """Charges that still owe something. The planner writes a PLANNED row for
    every unlocked period, at 0.00 where nothing is owed (a period without
    deliveries, every period after a force-ended term), and nothing ever
    settles those; a planned period that starts after the subscription's
    effective end owes nothing either. Positive conditions only: a negated one
    on the mostly-NULL ``cancelled_effective_at`` would drop rows in SQL.

    At a farm that collects outside jasmin nothing ever settles a planned row,
    so there one stops counting some months after its period began."""
    planned_and_owed = (
        Q(status=ChargeStatus.PLANNED)
        & Q(expected_amount__gt=0)
        & (
            Q(subscription__cancelled_effective_at__isnull=True)
            | Q(period_start__lte=F("subscription__cancelled_effective_at"))
        )
    )
    if not bills_through_jasmin():
        planned_and_owed &= Q(
            period_start__gt=timezone.localdate()
            - relativedelta(months=APPLICANT_RETENTION_MONTHS)
        )
    return Q(status__in=[ChargeStatus.ISSUED, ChargeStatus.PARTIAL]) | planned_and_owed


def _owed_invoices() -> Q:
    """Finalized invoices the reseller still owes. A storno or correction is a
    credit note, and an invoice a storno cancelled bills nothing any more, so
    only an unpaid plain invoice nothing has cancelled is owed. A storno of an
    invoice already paid leaves a refund the farm owes; nothing records refunds,
    so that one doesn't block either."""
    return Q(
        is_finalized=True,
        has_been_paid=False,
        document_type=DocumentType.INVOICE,
        cancelled_by_invoice__isnull=True,
    )


def _open_loans() -> Q:
    """Member loans the farm still owes: confirmed and not paid back. Repaying
    one needs the lender's name and bank details."""
    return Q(
        admin_confirmed=True,
        admin_rejected_at__isnull=True,
        paid_back_date__isnull=True,
    )


def unfunded_coop_shares() -> Q:
    """Coop share requests that came to nothing: never confirmed, never paid,
    and rejected (on their own or with the member's application) or cancelled.
    Nothing is owed on them."""
    return Q(
        admin_confirmed=False,
        paid_at__isnull=True,
        paid_back_date__isnull=True,
        transfer__isnull=True,
    ) & (
        Q(cancelled_at__isnull=False)
        | Q(admin_rejected_at__isnull=False)
        | Q(member__admin_rejected_at__isnull=False)
    )


def refunded_coop_shares() -> Q:
    """Coop share requests never confirmed whose money the farm has given back.
    Nothing is owed on them, but the row is the record of the payment."""
    return Q(admin_confirmed=False, paid_back_date__isnull=False)


class RetentionChecksMixin:
    """Retention-blocks checks, mixed into
    :class:`apps.gdpr.services.GDPRService`."""

    # ---------------------------------------------------------------
    # Retention pre-flight
    # ---------------------------------------------------------------

    @staticmethod
    def check_retention_blocks(user: JasminUser) -> list[str]:
        """:meth:`check_retention_blocks_for_subject` for a login user and the
        member and reseller records tied to it."""
        return GDPRService.check_retention_blocks_for_subject(
            ErasureSubject.of_user(user)
        )

    @staticmethod
    def check_retention_blocks_for_subject(subject: ErasureSubject) -> list[str]:
        """:meth:`retention_blockers_for_subject` as English sentences —
        empty list means OK."""
        return retention_reasons(GDPRService.retention_blockers_for_subject(subject))

    @staticmethod
    def retention_blockers_for_subject(
        subject: ErasureSubject,
    ) -> list[RetentionBlocker]:
        """Return why anonymizing ``subject`` is currently refused under
        Art. 17(3)(b), one coded blocker per obligation — empty list means OK.

        Refusal grounds (German law applied):

        - **GenG §5 / §15** — a ``CoopShare`` attached to the
          subject's Member blocks anonymization, unless it was requested and
          came to nothing, or was never paid for and the exit date is over
          (registry obligation
          while shares are held). Future: also block for 10 years
          after the last share is paid back (handled by a
          retention cron once it's wired).
        - **Member loan** — a confirmed ``MemberLoan`` without a
          ``paid_back_date``: the farm owes the money and repays it to the
          lender's name and account.
        - **HGB §257 / UStG §14b** — any **open** finalized invoice
          (``has_been_paid=False``, not a credit note, not cancelled by a
          storno) on the subject's reseller blocks anonymization. After
          payment + 10 years, retention is satisfied and a future cleanup cron
          will handle the historical rows.
        - **Active subscription** — a confirmed ``Subscription`` still
          running (its effective end — the cancellation date, else
          ``valid_until`` — open or to come) means
          an ongoing service relationship; anonymizing mid-contract would
          orphan an active billing slot.
        - **Open charge schedule** — a ``ChargeSchedule`` that still owes
          something: ``ISSUED`` / ``PARTIAL``, or ``PLANNED`` above 0.00 for
          a period within the subscription's term; same treatment as an
          open invoice.
        """
        today = timezone.localdate()

        # Soft retention: only OPEN shares / active subs / open charges block
        # anonymisation. The equity-history rows stay as statutory records;
        # anonymisation scrubs the member's PII columns while leaving
        # CoopShare.amount / cancelled_at intact. Member-based obligations only
        # apply when the subject has a Member row.
        member = subject.member
        coop_count = open_loan_count = active_sub_count = open_charge_count = 0
        if member is not None:
            open_loan_count = MemberLoan.objects.filter(
                _open_loans(), member=member
            ).count()
            # Block while equity is live (open) OR cancelled-but-not-yet-paid-
            # back: the co-op still owes the ex-member their Geschäftsanteile
            # (GenG §73 Auseinandersetzung, Art. 17(3)(b)) and must keep their
            # identity + payout details until ``paid_back_date`` is stamped.
            # Nothing is owed on a cancelled share nobody paid for, from the exit
            # date on, or on rows a coop share transfer settled: the equity moved
            # to another member.
            coop_count = GDPRService._open_coop_share_counts([member.pk]).get(
                member.pk, 0
            )
            active_sub_count = (
                subscriptions_running_on(today).filter(member=member).count()
            )
            open_charge_count = ChargeSchedule.objects.filter(
                _owed_charges(), member=member
            ).count()

        # Reseller side — for Members who are ALSO B2B customers, plus
        # pure Resellers with no Member row.
        open_invoice_count = 0
        if subject.reseller is not None:
            open_invoice_count = InvoiceReseller.objects.filter(
                _owed_invoices(), reseller=subject.reseller
            ).count()

        return GDPRService._retention_blockers(
            coop_count=coop_count,
            open_loan_count=open_loan_count,
            active_sub_count=active_sub_count,
            open_charge_count=open_charge_count,
            open_invoice_count=open_invoice_count,
        )

    @staticmethod
    def _open_coop_share_counts(member_ids: list[Any]) -> dict[Any, int]:
        """Coop share rows that still block anonymisation, per member.

        Live (uncancelled) equity blocks. Cancelled rows block while their equity
        isn't paid back: rows without ``paid_back_date`` that no transfer settled
        count as long as their amounts sum above zero, because a negative
        transfer row nets against the rows its shares came from. A cancelled row
        nobody paid for blocks only before its exit date, while its holder is
        still a member. A request that came to nothing, or whose money was given
        back, doesn't block.
        """
        if not member_ids:
            return {}
        counts: dict[Any, int] = defaultdict(int)
        live = (
            CoopShare.objects.filter(
                ~unfunded_coop_shares(),
                ~refunded_coop_shares(),
                member_id__in=member_ids,
                cancelled_at__isnull=True,
            )
            .values("member_id")
            .annotate(rows=Count("id"))
        )
        for row in live:
            counts[row["member_id"]] += row["rows"]
        not_paid_back = (
            CoopShare.objects.filter(
                ~unfunded_coop_shares(),
                Q(paid_at__isnull=False)
                | Q(cancelled_effective_at__gt=timezone.localdate()),
                member_id__in=member_ids,
                cancelled_at__isnull=False,
                paid_back_date__isnull=True,
                settled_by_transfer__isnull=True,
            )
            .values("member_id")
            .annotate(
                total=Sum("amount_of_coop_shares"),
                rows=Count("id", filter=Q(amount_of_coop_shares__gt=0)),
            )
        )
        for row in not_paid_back:
            if row["total"] > 0:
                counts[row["member_id"]] += row["rows"]
        return dict(counts)

    @staticmethod
    def _retention_blockers(
        *,
        coop_count: int,
        open_loan_count: int,
        active_sub_count: int,
        open_charge_count: int,
        open_invoice_count: int,
    ) -> list[RetentionBlocker]:
        """Build the blocker list from pre-counted obligations.

        Shared by :meth:`retention_blockers_for_subject` and
        :meth:`retention_blockers_bulk` so the two can't drift.
        """
        counts = (
            (RetentionBlockerCode.OPEN_COOP_SHARES, coop_count),
            (RetentionBlockerCode.OPEN_LOANS, open_loan_count),
            (RetentionBlockerCode.ACTIVE_SUBSCRIPTIONS, active_sub_count),
            (RetentionBlockerCode.OPEN_CHARGES, open_charge_count),
            (RetentionBlockerCode.UNPAID_INVOICES, open_invoice_count),
        )
        return [{"code": code, "count": count} for code, count in counts if count > 0]

    @staticmethod
    def retention_blockers_bulk(
        users: Iterable[JasminUser],
    ) -> dict[Any, list[RetentionBlocker]]:
        """Batched :meth:`retention_blockers_for_subject` for login users:
        ``{user_id: [blockers]}`` for many users in a CONSTANT number of
        queries (one grouped COUNT per obligation) instead of ~5 queries per
        user. Used by the office GDPR pending-deletions inbox, which must
        reflect current state per row.
        """
        user_ids = [u.id for u in users]
        if not user_ids:
            return {}
        today = timezone.localdate()

        # user_id -> member_id (Member.user is OneToOne) — one query.
        member_id_by_user: dict[Any, Any] = {
            user_id: member_id
            for member_id, user_id in Member.objects.filter(
                user_id__in=user_ids
            ).values_list("id", "user_id")
        }
        member_ids = list(member_id_by_user.values())

        def _grouped(qs, group_field: str) -> dict[Any, int]:
            return {
                row[group_field]: row["c"]
                for row in qs.values(group_field).annotate(c=Count("id"))
            }

        coop_by_member: dict[Any, int] = {}
        loan_by_member: dict[Any, int] = {}
        sub_by_member: dict[Any, int] = {}
        charge_by_member: dict[Any, int] = {}
        if member_ids:
            coop_by_member = GDPRService._open_coop_share_counts(member_ids)
            loan_by_member = _grouped(
                MemberLoan.objects.filter(_open_loans(), member_id__in=member_ids),
                "member_id",
            )
            sub_by_member = _grouped(
                subscriptions_running_on(today).filter(member_id__in=member_ids),
                "member_id",
            )
            charge_by_member = _grouped(
                ChargeSchedule.objects.filter(
                    _owed_charges(), member_id__in=member_ids
                ),
                "member_id",
            )

        invoice_by_user = _grouped(
            InvoiceReseller.objects.filter(
                _owed_invoices(), reseller__linked_user_id__in=user_ids
            ),
            "reseller__linked_user_id",
        )

        result: dict[Any, list[RetentionBlocker]] = {}
        for user_id in user_ids:
            member_id = member_id_by_user.get(user_id)
            result[user_id] = GDPRService._retention_blockers(
                coop_count=(
                    coop_by_member.get(member_id, 0) if member_id is not None else 0
                ),
                open_loan_count=(
                    loan_by_member.get(member_id, 0) if member_id is not None else 0
                ),
                active_sub_count=(
                    sub_by_member.get(member_id, 0) if member_id is not None else 0
                ),
                open_charge_count=(
                    charge_by_member.get(member_id, 0) if member_id is not None else 0
                ),
                open_invoice_count=invoice_by_user.get(user_id, 0),
            )
        return result
