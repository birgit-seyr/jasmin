"""What ``Subscription.clean`` checks against the stored row: a confirmed
subscription keeps its share type variation, and its term lies within that
variation and is covered by its default delivery station day. A confirmed
additional share is covered by confirmed base shares, and a confirmed renewal
of a base share continues a term that isn't cancelled.

The window checks judge a new subscription, a confirm (which builds its
deliveries), another variation or station day, an earlier start and a later
end. A save that shortens the term or touches other fields — a cancel, a
reject — keeps working on a stored row that already breaks them, or whose
station day was closed under it later.
"""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from ..errors import (
    SubscriptionOutsideShareTypeVariation,
    SubscriptionPredecessorCancelled,
    SubscriptionVariationLocked,
)
from .additional_share_policy import assert_confirmed_base_covers
from .subscription_service import SubscriptionService
from .variation_windows import sides_outside_variation

if TYPE_CHECKING:
    from ..models import Subscription


def refuse_invalid_change(subscription: Subscription) -> None:
    from ..models import Subscription

    # A missing start or variation is the field check's to report.
    if subscription.valid_from is None or subscription.share_type_variation_id is None:
        return
    stored = (
        None
        if subscription._state.adding
        else Subscription.objects.filter(pk=subscription.pk)
        .values(
            "share_type_variation_id",
            "default_delivery_station_day_id",
            "valid_from",
            "valid_until",
            "admin_confirmed",
        )
        .first()
    )
    if stored is None or (
        subscription.admin_confirmed and not stored["admin_confirmed"]
    ):
        _refuse_outside_variation(subscription, start=True, end=True)
        _refuse_station_day_gap(subscription)
        if subscription.admin_confirmed:
            assert_confirmed_base_covers(subscription)
            _refuse_cancelled_predecessor(subscription)
        return

    variation_changed = (
        subscription.share_type_variation_id != stored["share_type_variation_id"]
    )
    # Once confirmed, its Shares and ShareDeliveries are keyed by the variation;
    # an unconfirmed draft (an auto-renewal under review, say) may still move.
    if variation_changed and subscription.admin_confirmed:
        raise SubscriptionVariationLocked(
            "Cannot change a confirmed subscription's share_type_variation; "
            "create a new subscription instead.",
            field="share_type_variation",
        )
    starts_earlier = subscription.valid_from < stored["valid_from"]
    ends_later = _later(subscription.valid_until, stored["valid_until"])
    _refuse_outside_variation(
        subscription,
        start=variation_changed or starts_earlier,
        end=variation_changed or ends_later,
    )
    station_day_changed = (
        subscription.default_delivery_station_day_id
        != stored["default_delivery_station_day_id"]
    )
    if station_day_changed or starts_earlier or ends_later:
        _refuse_station_day_gap(subscription)


def _refuse_cancelled_predecessor(subscription: Subscription) -> None:
    """Refuse to confirm the renewal of a cancelled term.

    Three renewals are let through. One the office moved to another member no
    longer continues that term. One of an additional share is judged by its
    bases alone. And a member's exit stamps all their drafts cancelled, which
    the confirm of a departed member's subscription has its own rules for."""
    from ..models import Subscription

    if subscription.previous_subscription_id is None:
        return
    predecessor = Subscription.objects.filter(
        pk=subscription.previous_subscription_id,
        member_id=subscription.member_id,
        cancelled_at__isnull=False,
    ).first()
    if (
        predecessor is None
        or subscription.member.cancelled_at is not None
        or subscription.share_type_variation.share_type.is_additional_share_type
    ):
        return
    raise SubscriptionPredecessorCancelled(predecessor=predecessor.renewal_display_id)


def _later(date: datetime.date | None, than: datetime.date | None) -> bool:
    """Whether ``date`` lies after ``than``, an open end lying after all."""
    if date is None:
        return than is not None
    return than is not None and date > than


def _refuse_outside_variation(
    subscription: Subscription, *, start: bool, end: bool
) -> None:
    variation = subscription.share_type_variation
    outside = sides_outside_variation(
        variation, subscription.valid_from, subscription.valid_until
    )
    if start and "valid_from" in outside:
        raise SubscriptionOutsideShareTypeVariation(
            f"The subscription starts ({subscription.valid_from}) outside its "
            f"share type variation ({variation.valid_from} – "
            f"{variation.valid_until or 'open'}).",
            field="valid_from",
        )
    if end and "valid_until" in outside:
        raise SubscriptionOutsideShareTypeVariation(
            f"The subscription ends ({subscription.valid_until}) after its "
            f"share type variation ({variation.valid_until}).",
            field="valid_until",
        )


def _refuse_station_day_gap(subscription: Subscription) -> None:
    SubscriptionService.assert_delivery_station_day_covers_subscription(
        delivery_station_day=subscription.default_delivery_station_day,
        valid_from=subscription.valid_from,
        valid_until=subscription.valid_until,
    )
