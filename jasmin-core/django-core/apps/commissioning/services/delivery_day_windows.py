"""The windows of delivery days and delivery station days and what lies in
them: a successor never starts in the current week, a station day lies within
its delivery day, a delivery placed by hand lies on a running station day and
in its subscription's term, and a narrowed station day still holds its
deliveries, capacity reservations, imported weekly demand and the terms of the
subscriptions its chain covers.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable, Iterable
from typing import Literal

from django.utils import timezone

from apps.shared.iso_week_filters import iso_week_bound

from ..errors import (
    DeliveryStationDayOutlivesDeliveryDay,
    DeliveryStationDayStartsBeforeDeliveryDay,
    ShareDeliveryOutsideSubscriptionTerm,
    ShareDeliveryStationDayNotRunning,
    SuccessorStartsThisWeek,
)
from ..models import (
    CapacityReservation,
    DeliveryStationDay,
    ExternalShareDemand,
    Share,
    ShareDelivery,
    SharesDeliveryDay,
    Subscription,
)
from ..utils.iso_week_utils import (
    delivery_date_from_fields,
    iso_year_week,
    week_day_to_date,
)
from .subscription_term import effective_term_end

_Window = tuple[datetime.date, datetime.date | None]


def refuse_successor_this_week(
    model: type[SharesDeliveryDay] | type[DeliveryStationDay],
    new_data: dict,
) -> None:
    """A successor closes its open predecessor the day before it starts, and
    the succession moves only the weeks after today. Starting in the current
    week would leave this week's shares and deliveries on the closed
    predecessor, so a successor starts next week at the earliest."""
    valid_from = new_data["valid_from"]
    if valid_from > timezone.localdate():
        return
    group = {field: new_data[field] for field in model.overlap_unique_fields}
    if (
        model.objects.filter(**group, valid_until__isnull=True)
        .exclude(valid_from=valid_from)
        .exists()
    ):
        raise SuccessorStartsThisWeek(
            "A successor starts next week at the earliest: this week stays "
            "with the one it follows.",
            field="valid_from",
        )


def refuse_start_before_delivery_day(
    station_day_label: str,
    delivery_day: SharesDeliveryDay,
    valid_from: datetime.date,
) -> None:
    """A station day starts on or after its delivery day."""
    if valid_from < delivery_day.valid_from:
        raise DeliveryStationDayStartsBeforeDeliveryDay(
            station_day=station_day_label,
            new_valid_from=valid_from,
            delivery_day=str(delivery_day),
            delivery_day_valid_from=delivery_day.valid_from,
        )


def refuse_end_after_delivery_day(
    station_day_label: str,
    delivery_day: SharesDeliveryDay,
    valid_from: datetime.date,
    valid_until: datetime.date | None,
) -> None:
    """Once its delivery day ends, a station day starts before that and ends no
    later."""
    day_until = delivery_day.valid_until
    if day_until is not None and (
        valid_from > day_until or valid_until is None or valid_until > day_until
    ):
        raise DeliveryStationDayOutlivesDeliveryDay(
            station_day=station_day_label,
            delivery_day=str(delivery_day),
            delivery_day_valid_until=day_until,
        )


def refuse_delivery_outside_windows(
    station_day: DeliveryStationDay | None,
    share: Share,
    subscription: Subscription | None,
    week_moved: bool = True,
) -> None:
    """A delivery the office places or moves lies on a station day running in
    its share's week, and its day lies within its subscription's term — judged
    when it lands in another week."""
    monday = week_day_to_date(share.year, share.delivery_week, 0)
    if station_day is not None and not station_day.is_active_at(monday):
        raise ShareDeliveryStationDayNotRunning(
            # Members get this too, so it doesn't name the station, whose text
            # can hold a private host's name.
            f"The station day doesn't run in the week of {monday}.",
            field="delivery_station_day",
        )
    if subscription is None or not week_moved:
        return
    day = delivery_date_from_fields(
        share.year,
        share.delivery_week,
        share.changed_day_number,
        share.delivery_day.day_number,
    )
    term_end = effective_term_end(subscription)
    if day is None:
        return
    if day < subscription.valid_from or (term_end is not None and day > term_end):
        raise ShareDeliveryOutsideSubscriptionTerm(
            f"The delivery on {day} lies outside the subscription's term.",
            field="share",
        )


def stranded_after(
    station_day: DeliveryStationDay, new_valid_until: datetime.date
) -> int:
    """What a station day ending on ``new_valid_until`` would leave without a
    station day; see :func:`_stranded`."""
    return _stranded(
        station_day, iso_year_week(new_valid_until), "gt", valid_until=new_valid_until
    )


def stranded_before(
    station_day: DeliveryStationDay, new_valid_from: datetime.date
) -> int:
    """What a station day starting on ``new_valid_from`` would leave without a
    station day; see :func:`_stranded`."""
    return _stranded(
        station_day, iso_year_week(new_valid_from), "lt", valid_from=new_valid_from
    )


def _stranded(
    station_day: DeliveryStationDay,
    week: tuple[int, int],
    lookup: Literal["gt", "lt"],
    **narrowed: datetime.date,
) -> int:
    """The first kind of row that ``station_day`` narrowed to ``narrowed``
    would leave without a station day, counted: its deliveries, reservations or
    uploaded (not estimated) demand in the weeks ``lookup`` ``week``, or the
    subscriptions its chain stops covering. Estimated demand is replaced by
    the next upload of its week, so it holds no station day back."""
    counts: tuple[Callable[[], int], ...] = (
        lambda: (
            ShareDelivery.objects.filter(delivery_station_day=station_day)
            .filter(iso_week_bound(week, lookup, prefix="share__"))
            .count()
        ),
        lambda: (
            CapacityReservation.objects.filter(delivery_station_day=station_day)
            .filter(iso_week_bound(week, lookup, week_field="week"))
            .count()
        ),
        lambda: (
            ExternalShareDemand.objects.filter(
                delivery_station_day=station_day, is_estimate=False
            )
            .filter(iso_week_bound(week, lookup))
            .count()
        ),
        lambda: _newly_uncovered_subscriptions(station_day, narrowed),
    )
    for count in counts:
        if stranded := count():
            return stranded
    return 0


def _newly_uncovered_subscriptions(
    station_day: DeliveryStationDay, narrowed: dict[str, datetime.date]
) -> int:
    """The open subscriptions whose default station day lies on
    ``station_day``'s chain — the station's rows on that weekday, which a
    default's coverage follows — that the chain covers now and no longer would
    with ``station_day`` narrowed. A waiting-list entry holds no delivery or
    reservation, so only its term tells."""
    windows: dict[str, _Window] = {
        row_id: (valid_from, valid_until)
        for row_id, valid_from, valid_until in DeliveryStationDay.objects.filter(
            delivery_station_id=station_day.delivery_station_id,
            delivery_day__day_number=station_day.delivery_day.day_number,
        ).values_list("id", "valid_from", "valid_until")
    }
    current = windows[station_day.pk]
    after = {
        **windows,
        station_day.pk: (
            narrowed.get("valid_from", current[0]),
            narrowed.get("valid_until", current[1]),
        ),
    }
    return sum(
        1
        for default_id, valid_from, valid_until in Subscription.objects.filter(
            default_delivery_station_day_id__in=windows,
            cancelled_at__isnull=True,
            admin_rejected_at__isnull=True,
        )
        # A declined or expired offer left the list; confirming it, or offering
        # an expired one again, judges its station day in full.
        .exclude(
            waiting_list_status__in=[
                Subscription.WaitingListStatus.DECLINED,
                Subscription.WaitingListStatus.EXPIRED,
            ]
        )
        .values_list("default_delivery_station_day_id", "valid_from", "valid_until")
        if _covers(windows, default_id, valid_from, valid_until)
        and not _covers(after, default_id, valid_from, valid_until)
    )


def chain_reach(
    covered_until: datetime.date,
    successors: Iterable[_Window],
    valid_until: datetime.date,
) -> datetime.date:
    """How far a station day ending on ``covered_until`` and its successors,
    oldest first, reach without a gap, followed up to ``valid_until``."""
    for successor_from, successor_until in successors:
        if covered_until >= valid_until:
            break
        if successor_from > covered_until + datetime.timedelta(days=1):
            break
        if successor_until is None:
            return valid_until
        covered_until = max(covered_until, successor_until)
    return covered_until


def _covers(
    windows: dict[str, _Window],
    default_id: str,
    valid_from: datetime.date,
    valid_until: datetime.date | None,
) -> bool:
    """Whether the station day ``default_id`` and its successors in
    ``windows`` cover ``[valid_from, valid_until]`` without a gap."""
    default_from, default_until = windows[default_id]
    if default_from > valid_from:
        return False
    if valid_until is None or default_until is None:
        return True
    successors = sorted(
        (window for window in windows.values() if window[0] > default_from),
        key=lambda window: window[0],
    )
    return chain_reach(default_until, successors, valid_until) >= valid_until
