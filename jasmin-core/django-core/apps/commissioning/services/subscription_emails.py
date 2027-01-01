"""Cancelling a subscription for the office, with the email the member gets."""

from __future__ import annotations

import datetime
import logging
from collections.abc import Iterable
from typing import Any

from django.db import transaction

from apps.shared.display_formats import DisplayFormats
from apps.shared.tenant_urls import tenant_name

from ..models import Subscription
from .member_cancellation import lock_subscriptions
from .member_email import schedule_member_email
from .subscription_service import SubscriptionService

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


@transaction.atomic
def cancel_and_notify(
    subscription: Subscription,
    *,
    cancelled_by: Any,
    effective_at: datetime.date,
    reason: str | None = None,
) -> Subscription:
    """``cancel_subscription`` for a cancellation of the subscription
    itself, with one email to the member that also names the additional
    shares ending with it. A member's exit calls ``cancel_subscription``
    directly: the exit has an email of its own."""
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
    send_subscription_cancelled_email(
        subscription,
        ended_with_it=Subscription.objects.filter(
            pk__in=running_additional_ids, cancelled_at__isnull=False
        )
        .select_related("share_type_variation__share_type")
        .order_by("valid_from", "pk"),
    )
    return subscription
