"""A subscription whose following deliveries move to another station takes its
renewal along: an unconfirmed renewal would otherwise send the member back to
the station they left."""

from __future__ import annotations

import datetime
from typing import Any

from django.db import models, transaction

from ..errors import (
    DeliveryStationOverCapacity,
    SubscriptionDeliveryStationDayOutOfRange,
)
from ..models import DeliveryStationDay, Subscription
from .capacity_reservation_service import CapacityReservationService
from .subscription_deliveries import lock_before_delivery_change
from .subscription_service import SubscriptionService
from .subscription_term import effective_term_end


def lock_with_renewal(subscription_id: str) -> None:
    """Lock the subscription and its renewal, in the pk order a member exit and
    the reject of a renewal take the two in."""
    renewal_ids = Subscription.objects.filter(
        previous_subscription_id=subscription_id
    ).values_list("pk", flat=True)
    lock_before_delivery_change([subscription_id, *renewal_ids])


def lock_station_days(station_day: DeliveryStationDay) -> list[DeliveryStationDay]:
    """Every row of ``station_day``'s station and weekday, locked in the id
    order the capacity reservations lock them in."""
    return list(
        DeliveryStationDay.objects.select_for_update(of=("self",))
        .filter(
            delivery_station_id=station_day.delivery_station_id,
            delivery_day__day_number=station_day.delivery_day.day_number,
        )
        .select_related("delivery_day")
        .order_by("id")
    )


def station_day_on(
    station_days: list[DeliveryStationDay], on_date: datetime.date
) -> DeliveryStationDay | None:
    """The one of ``station_days`` in force on ``on_date``, the newest if
    several are."""
    in_force = [
        station_day
        for station_day in station_days
        if station_day.valid_from <= on_date
        and (station_day.valid_until is None or station_day.valid_until >= on_date)
    ]
    return max(in_force, key=lambda station_day: station_day.valid_from, default=None)


def move_default_station(
    subscription: Subscription,
    new_station_day: DeliveryStationDay,
    station_days: list[DeliveryStationDay],
) -> dict[str, Any] | None:
    """Make ``new_station_day``'s station the subscription's default, and that
    of its renewal where possible. ``station_days`` are the new station's rows
    for the weekday (``lock_station_days``); the caller holds the locks.

    The default is the station day that ran when the term began, if there is
    one, so the whole chain covers the term. A week restored after a pause and
    a renewal drafted later take the station from it.

    Returns the renewal's start and station when the renewal stays at another
    station than the new one, else ``None``.
    """
    # Loaded before the locks, so another move may have replaced it since.
    subscription.refresh_from_db(fields=["default_delivery_station_day"])
    old_station_day = subscription.default_delivery_station_day
    _set_default_station_day(
        subscription,
        station_day_on(station_days, subscription.valid_from) or new_station_day,
    )

    renewal = _running_renewal(subscription)
    if renewal is None:
        return None
    kept = renewal.default_delivery_station_day
    if _pickup_slot(kept) == _pickup_slot(new_station_day):
        return None
    if (
        not renewal.admin_confirmed
        and not renewal.on_waiting_list
        and _pickup_slot(kept) == _pickup_slot(old_station_day)
        and _move_draft(renewal, station_days)
    ):
        return None
    if kept is None:
        return None
    return {
        "valid_from": renewal.valid_from,
        "delivery_station_name": (
            kept.delivery_station.short_name or kept.delivery_station.public_name
        ),
        "delivery_day_number": kept.delivery_day.day_number,
    }


def _running_renewal(subscription: Subscription) -> Subscription | None:
    """The member's own next term, unless it was rejected or cancelled before
    it delivers anything."""
    renewal = (
        Subscription.objects.filter(
            previous_subscription_id=subscription.pk,
            member_id=subscription.member_id,
            admin_rejected_at__isnull=True,
        )
        .select_related(
            "share_type_variation__share_type",
            "default_delivery_station_day__delivery_day",
            "default_delivery_station_day__delivery_station__contact",
        )
        .first()
    )
    if renewal is None or renewal.cancelled_at is None:
        return renewal
    ends = effective_term_end(renewal)
    never_runs = ends is not None and ends < renewal.valid_from
    return None if never_runs or not renewal.admin_confirmed else renewal


def _pickup_slot(station_day: DeliveryStationDay | None) -> tuple[str, int] | None:
    """Station and weekday: what stays the same when a station day is succeeded
    by another row."""
    if station_day is None:
        return None
    return station_day.delivery_station_id, station_day.delivery_day.day_number


def _move_draft(renewal: Subscription, station_days: list[DeliveryStationDay]) -> bool:
    """Move the unconfirmed renewal and the places it holds. ``False``, with
    nothing changed, when the station doesn't run through the new term or is
    full in it."""
    station_day = station_day_on(station_days, renewal.valid_from)
    if station_day is None:
        return False
    try:
        SubscriptionService.assert_delivery_station_day_covers_subscription(
            delivery_station_day=station_day,
            valid_from=renewal.valid_from,
            valid_until=renewal.valid_until,
        )
        with transaction.atomic():
            _set_default_station_day(renewal, station_day)
            CapacityReservationService.reserve_for_subscription(renewal)
    except SubscriptionDeliveryStationDayOutOfRange, DeliveryStationOverCapacity:
        return False
    return True


def _set_default_station_day(
    subscription: Subscription, station_day: DeliveryStationDay
) -> None:
    """Save the station day a subscription delivers to by default.

    Skips ``Subscription.clean``: it wants a station day that covers the whole
    term, and a member may move to a station that opened during it. ``save()``
    of the base model still sends the signal the audit log listens to.
    """
    if subscription.default_delivery_station_day_id == station_day.pk:
        return
    subscription.default_delivery_station_day = station_day
    models.Model.save(subscription, update_fields=["default_delivery_station_day"])
