"""Applicants and trial members who never joined, for the retention sweep."""

from __future__ import annotations

import datetime

from dateutil.relativedelta import relativedelta
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from apps.commissioning.models import (
    CoopShare,
    Member,
    MemberLoan,
    Subscription,
    UserInvitation,
)
from apps.commissioning.models.choices import InvitationStatus
from apps.commissioning.services.subscription_term import subscriptions_running_on
from apps.payments.constants import ChargeStatus
from apps.payments.models import ChargeSchedule
from apps.shared.retention import APPLICANT_RETENTION_MONTHS, EX_MEMBER_RETENTION_YEARS

from .retention import (
    bills_through_jasmin,
    refunded_coop_shares,
    unfunded_coop_shares,
)
from .subjects import anonymized_member_q


def _over_since(cutoff: datetime.date) -> Q:
    """Members rejected by ``cutoff``, or on a trial that was over by then.

    A trial is over once the member's last confirmed subscription has ended; a
    trial member without one counts from the day they were admitted. An
    application nobody has decided on isn't over, nor is a subscription one:
    the person is still waiting for an answer. A trial member who has asked for
    cooperative shares is about to join.

    The office re-admits a rejected applicant by inviting them again, which
    leaves the rejection in place until they accept, and after that too while
    their cooperative shares are still missing.
    """
    subscriptions = Subscription.objects.filter(member=OuterRef("pk"))
    # One left undecided by a rejection waits for no answer any more.
    undecided = subscriptions.filter(
        Q(member__admin_rejected_at__isnull=True)
        | Q(created_at__gt=OuterRef("admin_rejected_at")),
        admin_confirmed=False,
        admin_rejected_at__isnull=True,
        cancelled_at__isnull=True,
    )
    recently_applied_or_answered = subscriptions.filter(
        Q(created_at__date__gt=cutoff) | Q(admin_rejected_at__date__gt=cutoff)
    )
    still_running = subscriptions_running_on(
        cutoff + datetime.timedelta(days=1)
    ).filter(member=OuterRef("pk"))
    coop_shares = CoopShare.objects.filter(
        ~unfunded_coop_shares(),
        ~refunded_coop_shares(),
        member=OuterRef("pk"),
        cancelled_at__isnull=True,
    )
    invited_again = UserInvitation.objects.filter(
        Q(member=OuterRef("pk")) | Q(user=OuterRef("user")),
    ).filter(
        Q(created_at__date__gt=cutoff)
        | Q(
            status=InvitationStatus.ACCEPTED,
            created_at__gt=OuterRef("admin_rejected_at"),
        )
    )

    rejected = Q(admin_confirmed=False, admin_rejected_at__date__lte=cutoff)
    trial_over = (
        Q(
            is_trial=True,
            admin_rejected_at__isnull=True,
            on_waiting_list=False,
            created_at__date__lte=cutoff,
        )
        & (Q(admin_confirmed=True) | Q(cancelled_at__isnull=False))
        & (Q(admin_confirmed_at__isnull=True) | Q(admin_confirmed_at__date__lte=cutoff))
        & (
            Q(cancelled_effective_at__isnull=True)
            | Q(cancelled_effective_at__lte=cutoff)
        )
        & Q(~Exists(still_running), ~Exists(coop_shares))
    )
    return (rejected | trial_over) & Q(
        ~Exists(undecided),
        ~Exists(recently_applied_or_answered),
        ~Exists(invited_again),
    )


def _charged() -> QuerySet[ChargeSchedule]:
    """The outer member's charges that are accounting records. A planned one is
    only a forecast at a farm that collects its money outside jasmin."""
    charges = ChargeSchedule.objects.filter(
        member=OuterRef("pk"), expected_amount__gt=0
    ).exclude(status=ChargeStatus.WAIVED)
    if bills_through_jasmin():
        return charges
    return charges.exclude(status=ChargeStatus.PLANNED)


def lapsed_applicants(today: datetime.date | None = None) -> QuerySet[Member]:
    """Rejected applicants and trial members who never joined, past their
    retention and not yet anonymised.

    Whoever was charged for something or paid for a cooperative share keeps the
    longer retention: the payment is an accounting record, and it needs the
    person it came from. So does whoever had a regular subscription, a customer
    also at a farm that collects its money outside jasmin. A lender stays: the
    loan is an accounting record too, and only one not yet paid back blocks an
    erasure by itself.
    """
    today = today or timezone.localdate()
    regular_subscriptions = Subscription.objects.filter(
        member=OuterRef("pk"), admin_confirmed=True, is_trial=False
    )
    paid_shares = CoopShare.objects.filter(
        Q(paid_at__isnull=False) | Q(paid_back_date__isnull=False),
        member=OuterRef("pk"),
    )
    loans = MemberLoan.objects.filter(
        member=OuterRef("pk"), admin_rejected_at__isnull=True
    )
    return (
        Member.objects.filter(
            _over_since(today - relativedelta(months=APPLICANT_RETENTION_MONTHS))
            & ~Exists(_charged())
            & ~Exists(paid_shares)
            & ~Exists(regular_subscriptions)
            | _over_since(today - relativedelta(years=EX_MEMBER_RETENTION_YEARS))
        )
        .filter(~Exists(loans))
        .exclude(anonymized_member_q())
        .order_by("pk")
    )
