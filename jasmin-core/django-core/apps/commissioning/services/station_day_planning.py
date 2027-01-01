"""The planned contents of the weeks a station day newly covers.

Planning writes a row for every station running in the week, so a station that
joins a planned week has none until the plan is brought to it. It is brought per
share (week and size) as a whole, never article by article, so that a box never
mixes two plans.

A station switched on again can hold a part of the plan: changing one article
while it was off removed that article's row and wrote it for the active stations
only. What is left of the plan is completed, a share of its own is not touched.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from functools import cache

from django.db import transaction
from django.utils import timezone
from isoweek import Week

from apps.shared.host_capabilities import host_capabilities
from apps.shared.iso_week_filters import iso_week_bound

from ..models import (
    DefaultShareContent,
    DeliveryStation,
    DeliveryStationDay,
    Forecast,
    Share,
    ShareContent,
    SharesDeliveryDay,
)
from .recompute import recompute_shares
from .share_demand_service import ShareDemandService

# Year, delivery week and share type variation id.
_ShareKey = tuple[int, int, str]
# Article id, unit and size.
_Slot = tuple[str, str, str]
# A station's rows with an amount in one share.
_Plan = dict[_Slot, ShareContent]
# Year, delivery week, article id, unit and size.
_ForecastKey = tuple[int, int, str, str, str]

_UNIQUE_FIELDS = ("share", "share_article", "delivery_station", "unit", "size")
# The bulk packing buffer frozen on a finalized row includes its own station's
# percentage; left empty, the packing list takes the new station's.
_NOT_COPIED = {
    "id",
    "created_at",
    "created_by",
    "percentage_added_to_bulk_packing_list",
}
_COPIED_FIELDS = [
    field
    for field in ShareContent._meta.concrete_fields
    if field.name not in {*_UNIQUE_FIELDS, *_NOT_COPIED}
]


@transaction.atomic
def plan_newly_covered_weeks(
    station_day: DeliveryStationDay, before: DeliveryStationDay | None = None
) -> int:
    """Bring the planned contents to the station of ``station_day`` for every
    week from the current one on that the row newly covers.

    ``before`` is the row that served the station on this day until now, its own
    earlier window or the open row it succeeds: a cell empty in one of its weeks
    was left empty by the office. The weeks before the current one have been
    delivered and stay as they are.

    For each share, the first that applies:

    1. the station has contents with an amount there: nothing is added;
    2. its pickup day moved: its own contents from the day it left;
    3. the other stations of the day all hold the same plan: that plan;
    4. the long-term plan.

    Returns the number of rows written.
    """
    contents = _write_plan(station_day, _newly_covered(station_day, before))
    recompute_shares(_demanded_share_ids(contents, station_day))
    return len(contents)


@transaction.atomic
def plan_switched_on_station(station: DeliveryStation) -> None:
    """Bring a station that was switched on the contents planned without it, as
    planning writes none for a station that is switched off.

    As :func:`plan_newly_covered_weeks` for each of its days that isn't over,
    but a share it still holds an unchanged part of the plan in gets the rest.
    """
    demanded: set[str] = set()
    # The newest first: in a host a day still open after a move would otherwise
    # hand its contents to the day the station moved to.
    for station_day in (
        DeliveryStationDay.current.active_at_date_or_future(timezone.localdate())
        .filter(delivery_station=station)
        .select_related("delivery_day")
        .order_by("-valid_from", "pk")
    ):
        contents = _write_plan(
            station_day, _newly_covered(station_day, None), complete=True
        )
        demanded |= _demanded_share_ids(contents, station_day)
    # Once for all days, so that the stock locks are taken in one sorted pass.
    recompute_shares(demanded)


def _write_plan(
    station_day: DeliveryStationDay,
    is_new: Callable[[int, int], bool],
    *,
    complete: bool = False,
) -> list[ShareContent]:
    """Write the station's missing contents and return them; with ``complete``
    also in the shares it holds a part of the plan in."""
    plans, kept = _plans_to_take_over(station_day, is_new, complete=complete)
    long_term = _long_term_to_take_over(is_new, plans, kept)
    shares = _shares(
        station_day.delivery_day,
        {key for key, plan in plans.items() if plan}
        | {_share_key(default) for default in long_term},
    )
    forecast_ids = _forecast_ids(long_term)
    contents = [
        _copy(source, shares[key], station_day)
        for key, plan in plans.items()
        for source in plan.values()
    ] + [
        _from_long_term(default, shares[_share_key(default)], station_day, forecast_ids)
        for default in long_term
    ]
    if not contents:
        return []

    # A row the station already has here is an unfilled one, kept for its
    # forecast: it takes the amount and keeps the forecast.
    ShareContent.objects.bulk_create(
        contents,
        update_conflicts=True,
        unique_fields=_UNIQUE_FIELDS,
        update_fields=[
            field.name for field in _COPIED_FIELDS if field.name != "forecast"
        ],
    )
    return contents


def _newly_covered(
    station_day: DeliveryStationDay, before: DeliveryStationDay | None
) -> Callable[[int, int], bool]:
    this_monday = Week.withdate(timezone.localdate()).monday()

    @cache
    def is_new(year: int, week: int) -> bool:
        monday = Week(year, week).monday()
        return (
            monday >= this_monday
            and station_day.delivery_day.is_active_at(monday)
            and station_day.is_active_at(monday)
            and not (before is not None and before.is_active_at(monday))
        )

    return is_new


def _plans_to_take_over(
    station_day: DeliveryStationDay,
    is_new: Callable[[int, int], bool],
    *,
    complete: bool,
) -> tuple[dict[_ShareKey, _Plan], dict[_ShareKey, _Plan]]:
    """The contents the station takes over, for every share that doesn't follow
    the long-term plan; an empty plan where the station has contents already.

    With ``complete`` such a share takes what it lacks of the plan instead. The
    second result holds the station's own contents there.
    """
    station_id = station_day.delivery_station_id
    today = Week.withdate(timezone.localdate())
    this_week = (today.year, today.week)
    # share -> delivery day -> the station's own plan there
    own: dict[_ShareKey, dict[str, _Plan]] = defaultdict(lambda: defaultdict(dict))
    for content in (
        ShareContent.objects.filter(
            iso_week_bound(this_week, "gte", prefix="share__"),
            delivery_station_id=station_id,
            amount__gt=0,
        )
        .select_related("share")
        .order_by("pk")
    ):
        share = content.share
        if is_new(share.year, share.delivery_week):
            own[_share_key(share)][share.delivery_day_id][_slot(content)] = content

    own_days = list(
        DeliveryStationDay.objects.filter(delivery_station_id=station_id).exclude(
            pk=station_day.pk
        )
    )
    plans: dict[_ShareKey, _Plan] = {}
    kept: dict[_ShareKey, _Plan] = {}
    for key, by_day in own.items():
        if station_day.delivery_day_id in by_day:
            if complete:
                kept[key] = by_day[station_day.delivery_day_id]
            else:
                plans[key] = {}
        elif moved := _moved_plan(by_day, own_days, Week(key[0], key[1]).monday()):
            plans[key] = moved

    # Only the shares left open: the contents of all other stations are many.
    undecided = {
        share.pk: _share_key(share)
        for share in Share.objects.filter(
            iso_week_bound(this_week, "gte"),
            delivery_day_id=station_day.delivery_day_id,
        )
        if is_new(share.year, share.delivery_week) and _share_key(share) not in plans
    }
    if undecided:
        for key, plan in _common_plans(station_day, undecided).items():
            plans[key] = _missing_rows(plan, kept.get(key, {}))
    return plans, kept


def _missing_rows[Row: (ShareContent, DefaultShareContent)](
    plan: Mapping[_Slot, Row], kept: _Plan
) -> dict[_Slot, Row]:
    """The rows of ``plan`` beside the ``kept`` ones; none where a kept one isn't
    in the plan with the same amount, as the share then has a plan of its own."""
    for slot, content in kept.items():
        planned = plan.get(slot)
        if planned is None or planned.amount != content.amount:
            return {}
    return {slot: row for slot, row in plan.items() if slot not in kept}


def _long_term_to_take_over(
    is_new: Callable[[int, int], bool],
    plans: dict[_ShareKey, _Plan],
    kept: dict[_ShareKey, _Plan],
) -> list[DefaultShareContent]:
    """The long-term rows of the shares ``plans`` leaves open."""
    by_share: dict[_ShareKey, dict[_Slot, DefaultShareContent]] = defaultdict(dict)
    for default in _long_term_rows():
        key = _share_key(default)
        if key not in plans and is_new(default.year, default.delivery_week):
            by_share[key][_slot(default)] = default
    return [
        default
        for key, plan in by_share.items()
        for default in _missing_rows(plan, kept.get(key, {})).values()
    ]


def _moved_plan(
    by_day: dict[str, _Plan],
    own_days: list[DeliveryStationDay],
    monday: datetime.date,
) -> _Plan:
    """The station's contents on the delivery day it left: of several, the one
    it left last, and of those left together the one it came to last.

    A host that keeps the delivery stations delivers to each on one day only, so
    contents on another day always come from a move there, also while the old
    station day is still open. Otherwise an open one is a second pickup day with
    a plan of its own.
    """
    one_day_only = not host_capabilities()["delivery_stations"]
    left = [
        day_id
        for day_id in by_day
        if one_day_only
        or not any(
            day.delivery_day_id == day_id and day.is_active_at(monday)
            for day in own_days
        )
    ]
    if not left:
        return {}
    never = (datetime.date.min, datetime.date.min)
    served: dict[str, tuple[datetime.date, datetime.date]] = {}
    for day in own_days:
        served[day.delivery_day_id] = max(
            (day.valid_until or datetime.date.max, day.valid_from),
            served.get(day.delivery_day_id, never),
        )
    # The id last, so that every week and size takes the same day.
    return by_day[max(left, key=lambda day_id: (served.get(day_id, never), day_id))]


def _common_plans(
    station_day: DeliveryStationDay, shares: dict[str, _ShareKey]
) -> dict[_ShareKey, _Plan]:
    """For each of the day's ``shares`` the plan of its other stations running in
    the week, where all that have one hold the same; contents an ended station
    left behind don't count."""
    others = [
        day
        for day in DeliveryStationDay.objects.filter(
            delivery_day_id=station_day.delivery_day_id,
            delivery_station__is_active=True,
        )
        if day.delivery_station_id != station_day.delivery_station_id
    ]
    # share -> delivery station -> its plan
    on_the_day: dict[_ShareKey, dict[str, _Plan]] = defaultdict(
        lambda: defaultdict(dict)
    )
    for content in (
        ShareContent.objects.filter(share_id__in=shares, amount__gt=0)
        .exclude(delivery_station_id=station_day.delivery_station_id)
        .order_by("pk")
    ):
        by_station = on_the_day[shares[content.share_id]]
        by_station[content.delivery_station_id][_slot(content)] = content

    common: dict[_ShareKey, _Plan] = {}
    for key, by_station in on_the_day.items():
        monday = Week(key[0], key[1]).monday()
        running = {
            day.delivery_station_id for day in others if day.is_active_at(monday)
        }
        plans = [plan for station, plan in by_station.items() if station in running]
        amounts = {
            frozenset((slot, content.amount) for slot, content in plan.items())
            for plan in plans
        }
        if len(amounts) == 1:
            common[key] = plans[0]
    return common


def _slot(row: ShareContent | DefaultShareContent) -> _Slot:
    return (row.share_article_id, row.unit, row.size)


def _long_term_rows() -> list[DefaultShareContent]:
    """The long-term plan rows from the current week on whose size runs in
    their week; a row for a week its size doesn't run in plans no delivery."""
    this_week = Week.withdate(timezone.localdate())
    return [
        default
        for default in DefaultShareContent.objects.filter(
            iso_week_bound((this_week.year, this_week.week), "gte")
        ).select_related("share_type_variation", "share_article")
        if default.share_type_variation.is_active_at(
            Week(default.year, default.delivery_week).monday()
        )
    ]


def _share_key(row: Share | DefaultShareContent) -> _ShareKey:
    return (row.year, row.delivery_week, row.share_type_variation_id)


def _forecast_key(row: Forecast | DefaultShareContent) -> _ForecastKey:
    return (row.year, row.delivery_week, row.share_article_id, row.unit, row.size)


def _forecast_ids(defaults: list[DefaultShareContent]) -> dict[_ForecastKey, str]:
    """The ids of the forecasts in the rows' weeks, by week, article, unit
    and size."""
    return {
        _forecast_key(forecast): forecast.pk
        for forecast in Forecast.objects.filter(
            year__in={default.year for default in defaults},
            delivery_week__in={default.delivery_week for default in defaults},
            share_article_id__in={default.share_article_id for default in defaults},
        ).only("year", "delivery_week", "share_article", "unit", "size")
    }


def _shares(
    delivery_day: SharesDeliveryDay, keys: Iterable[_ShareKey]
) -> dict[_ShareKey, Share]:
    """The delivery day's shares of ``keys``, the missing ones created."""
    wanted = set(keys)
    if not wanted:
        return {}

    def fetch() -> dict[_ShareKey, Share]:
        return {
            _share_key(share): share
            for share in Share.objects.filter(
                delivery_day=delivery_day,
                year__in={key[0] for key in wanted},
                delivery_week__in={key[1] for key in wanted},
                share_type_variation_id__in={key[2] for key in wanted},
            ).select_related("delivery_day")
            if _share_key(share) in wanted
        }

    shares = fetch()
    missing = [
        Share.build_for_delivery(
            year=year,
            delivery_week=week,
            delivery_day=delivery_day,
            share_type_variation_id=variation_id,
        )
        for year, week, variation_id in wanted - shares.keys()
    ]
    if missing:
        Share.objects.bulk_create(missing, ignore_conflicts=True)
        # Re-fetched, so that a share a concurrent writer inserted meanwhile
        # is the one used.
        shares = fetch()
    Share.heal_day_fields(shares.values())
    return shares


def _copy(
    source: ShareContent, share: Share, station_day: DeliveryStationDay
) -> ShareContent:
    """``source``'s row for the station, a finalized one finalized as well: an
    open row would reopen its planning for the whole week."""
    return ShareContent(
        share=share,
        share_article_id=source.share_article_id,
        delivery_station_id=station_day.delivery_station_id,
        unit=source.unit,
        size=source.size,
        **{field.attname: getattr(source, field.attname) for field in _COPIED_FIELDS},
    )


def _from_long_term(
    default: DefaultShareContent,
    share: Share,
    station_day: DeliveryStationDay,
    forecast_ids: dict[_ForecastKey, str],
) -> ShareContent:
    return ShareContent(
        share=share,
        share_article_id=default.share_article_id,
        delivery_station_id=station_day.delivery_station_id,
        unit=default.unit,
        size=default.size,
        amount=default.amount,
        seller_id=default.seller_id,
        # The week's forecast of the slot, which a planned harvest needs.
        forecast_id=forecast_ids.get(_forecast_key(default)),
        packing_station=default.share_article.default_packing_station,
        kg_per_piece=default.share_article.kg_per_unit(default.unit, default.size),
    )


def _demanded_share_ids(
    contents: list[ShareContent], station_day: DeliveryStationDay
) -> set[str]:
    """The shares of the new rows in the weeks the station has demand in, whose
    amounts have to be booked.

    A station that joins a day has none yet, so its rows take nothing from stock,
    and the delivery or the import that brings the demand recomputes the share.
    Recomputing every share anyway would take seconds for each station of a
    planned season.
    """
    if not contents:
        return set()
    demanded_weeks = {
        row["delivery_week"]
        for row in ShareDemandService.aggregated_rows(
            delivery_weeks={content.share.delivery_week for content in contents},
            delivery_day_id=station_day.delivery_day_id,
            delivery_station_id=station_day.delivery_station_id,
        )
    }
    return {
        content.share_id
        for content in contents
        if content.share.delivery_week in demanded_weeks
    }
