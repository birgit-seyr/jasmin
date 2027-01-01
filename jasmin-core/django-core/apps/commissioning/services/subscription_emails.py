"""Cancelling a subscription for the office: its renewal goes with it, and the
member gets one email."""

from __future__ import annotations

import datetime
import logging
from collections.abc import Iterable
from typing import Any

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.shared.display_formats import DisplayFormats
from apps.shared.tenant_urls import tenant_name

from ..models import Subscription
from .additional_share_policy import (
    base_terms,
    coverage_end,
    end_additional_shares_past_base,
)
from .member_cancellation import _force_end_subscription, lock_subscriptions
from .member_email import schedule_member_email
from .renewal import decline_renewal
from .subscription_service import SubscriptionService
from .subscription_term import effective_term_end

logger = logging.getLogger(__name__)


def _ended_label(subscription: Subscription, formats: DisplayFormats) -> str:
    """The share's name and its last day, or the name alone for one that is
    cancelled before it starts."""
    name = subscription.share_type_variation.share_type.name or ""
    last_day = subscription.cancelled_effective_at
    if last_day is None or last_day < subscription.valid_from:
        return name
    return f"{name} ({formats.format_date(last_day)})"


def send_subscription_cancelled_email(
    subscription: Subscription, *, ended_with_it: Iterable[Subscription] = ()
) -> None:
    """Tell the member their subscription is cancelled, when it ends, and which
    additional shares end with it. Sent on commit; nothing for a member without
    an email address."""
    member = subscription.member
    if not member.email:
        return
    formats = DisplayFormats.current()
    schedule_member_email(
        member,
        slug="commissioning.subscription_cancelled",
        context={
            "tenant_name": tenant_name(),
            "member": {"first_name": member.first_name or ""},
            "share_type_name": subscription.share_type_variation.share_type.name or "",
            "cancelled_effective_at": formats.format_date(
                subscription.cancelled_effective_at
            ),
            "ended_with_it": ", ".join(
                _ended_label(ended, formats) for ended in ended_with_it
            ),
        },
        logger=logger,
        log_error_event="subscription_cancelled.email_failed",
        log_not_sent_event="subscription_cancelled.email_not_sent",
    )


def _end_renewal(
    subscription: Subscription,
    *,
    cancelled_by: Any,
    effective_at: datetime.date,
    reason: str | None,
    withdraw_confirmed: bool,
) -> None:
    """End the renewal of ``subscription``, which ends on ``effective_at``, and
    the renewals behind it.

    An unconfirmed one is deleted as a declined renewal. A confirmed one is
    cancelled to the Sunday before it starts, so that it never runs, but only
    with ``withdraw_confirmed``. So is one already under notice that would still
    run until a later date: it keeps its first reason, while the new date and
    user replace the old ones, which the audit log keeps. One the office moved
    to another member is that member's own subscription and stays."""
    renewal = (
        Subscription.objects.select_for_update()
        .filter(
            # A member's exit cancels drafts too, and those never run.
            Q(cancelled_at__isnull=True)
            | Q(admin_confirmed=True, cancelled_effective_at__gte=F("valid_from")),
            previous_subscription_id=subscription.pk,
            member_id=subscription.member_id,
            admin_rejected_at__isnull=True,
        )
        .first()
    )
    if renewal is None:
        return
    if not renewal.admin_confirmed:
        # Before the delete, which clears the link that finds the next one.
        _end_renewal(
            renewal,
            cancelled_by=cancelled_by,
            effective_at=effective_at,
            reason=reason,
            withdraw_confirmed=withdraw_confirmed,
        )
        decline_renewal(renewal)
        renewal.delete()
        return
    if not withdraw_confirmed:
        return
    # A renewal whose start was moved into this term ends together with it.
    last_day = max(effective_at, renewal.valid_from - datetime.timedelta(days=1))
    term_end = effective_term_end(renewal)
    if term_end is not None and last_day >= term_end:
        return
    if renewal.cancelled_at is not None:
        # ``cancel_subscription`` returns a cancelled row as it is. The renewals
        # behind this one were settled when it was cancelled.
        _force_end_subscription(
            renewal,
            effective=last_day,
            now=timezone.now(),
            cancelled_by=cancelled_by,
        )
        end_additional_shares_past_base(renewal, cancelled_by)
        return
    SubscriptionService().cancel_subscription(
        renewal, cancelled_by=cancelled_by, effective_at=last_day, reason=reason
    )
    _end_renewal(
        renewal,
        cancelled_by=cancelled_by,
        effective_at=last_day,
        reason=reason,
        withdraw_confirmed=True,
    )


def _delete_additional_renewals_without_base(
    base: Subscription,
    *,
    cancelled_by: Any,
    effective_at: datetime.date,
    reason: str | None,
) -> None:
    """Delete the member's unconfirmed renewals of additional shares that no
    base share covers on their first day, now that ``base`` is cancelled. A
    draft base counts: the office may still confirm both."""
    if base.share_type_variation.share_type.is_additional_share_type:
        return
    drafts = Subscription.objects.filter(
        member_id=base.member_id,
        share_type_variation__share_type__is_additional_share_type=True,
        admin_confirmed=False,
        admin_rejected_at__isnull=True,
        cancelled_at__isnull=True,
        previous_subscription__member_id=base.member_id,
        # A draft behind another draft goes with that one.
        previous_subscription__admin_confirmed=True,
    ).select_related("previous_subscription")
    terms = base_terms(base.member_id, confirmed_only=False)
    for draft in drafts:
        previous = draft.previous_subscription
        if previous is None or coverage_end(terms, draft.valid_from) is not None:
            continue
        _end_renewal(
            previous,
            cancelled_by=cancelled_by,
            effective_at=effective_at,
            reason=reason,
            withdraw_confirmed=False,
        )


@transaction.atomic
def cancel_and_notify(
    subscription: Subscription,
    *,
    cancelled_by: Any,
    effective_at: datetime.date,
    reason: str | None = None,
    cancel_renewal: bool = False,
) -> Subscription:
    """``cancel_subscription`` for a cancellation of the subscription
    itself, with one email to the member that also names the additional
    shares ending with it. Its unconfirmed renewal is deleted; a confirmed one
    is withdrawn with ``cancel_renewal`` and runs as planned without.

    A member's exit calls ``cancel_subscription`` directly: it ends every
    subscription and draft of the member itself and has an email of its own."""
    # Locked before the check, so of two cancels at once only one emails; all of
    # the member's, as the additional shares can end with this one.
    lock_subscriptions(subscription.member_id)
    subscription.refresh_from_db()
    if subscription.cancelled_at is not None:
        return subscription
    running_additional_ids = list(
        Subscription.objects.filter(
            member_id=subscription.member_id,
            admin_confirmed=True,
            cancelled_at__isnull=True,
            share_type_variation__share_type__is_additional_share_type=True,
        )
        .exclude(pk=subscription.pk)
        .values_list("pk", flat=True)
    )
    SubscriptionService().cancel_subscription(
        subscription,
        cancelled_by=cancelled_by,
        effective_at=effective_at,
        reason=reason,
    )
    _end_renewal(
        subscription,
        cancelled_by=cancelled_by,
        effective_at=effective_at,
        reason=reason,
        withdraw_confirmed=cancel_renewal,
    )
    _delete_additional_renewals_without_base(
        subscription,
        cancelled_by=cancelled_by,
        effective_at=effective_at,
        reason=reason,
    )
    # A renewal that never starts says nothing new beside the term before it,
    # which the email already names.
    ended_with_it = (
        Subscription.objects.filter(
            pk__in=running_additional_ids, cancelled_at__isnull=False
        )
        .exclude(
            previous_subscription__in=[subscription.pk, *running_additional_ids],
            previous_subscription__cancelled_at__isnull=False,
            cancelled_effective_at__lt=F("valid_from"),
        )
        .select_related("share_type_variation__share_type")
        .order_by("valid_from", "pk")
    )
    send_subscription_cancelled_email(subscription, ended_with_it=ended_with_it)
    return subscription
