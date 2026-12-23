"""Reusable ISO-week date/datetime helpers."""

from __future__ import annotations

import datetime as _dt
from typing import TYPE_CHECKING, NamedTuple

from django.utils import timezone
from isoweek import Week

if TYPE_CHECKING:
    from ..models import Order, ShareDelivery


def week_day_to_date(year: int, week: int, day_index: int) -> _dt.date:
    """Convert (ISO year, ISO week, day index 0=Mon…6=Sun) to a calendar date.

    Raises ``ValueError`` on a week the year doesn't have (week 53 of a
    52-week year) or a day index outside 0-6, rather than carrying it into
    the neighbouring week or year. Query parameters, request bodies and
    composite ids refuse such a value as a 400 before it gets here.
    """
    if not 0 <= day_index <= 6:
        raise ValueError(f"Day index {day_index} is not 0 (Mon) to 6 (Sun).")
    return _dt.date.fromisocalendar(year, week, day_index + 1)


def week_day_window(
    year: int, week: int, day_index: int
) -> tuple[_dt.datetime, _dt.datetime]:
    """The first and the last second of :func:`week_day_to_date`'s day, in the
    current time zone."""
    day = week_day_to_date(year, week, day_index)
    return (
        timezone.make_aware(_dt.datetime.combine(day, _dt.time(0, 0, 0))),
        timezone.make_aware(_dt.datetime.combine(day, _dt.time(23, 59, 59))),
    )


def delivery_date_from_fields(
    year: int,
    delivery_week: int,
    changed_day_number: int | None,
    delivery_day_number: int,
) -> _dt.date | None:
    """Core of :func:`share_delivery_date`, taking the raw Share fields.

    Callers that fetched a Share via ``.values(...)`` — to avoid instantiating
    full model instances in a hot loop — resolve the date through this instead
    of the duck-typed variant, keeping one implementation of the day-priority
    rule. Day priority: explicit ``changed_day_number`` override, else the
    SharesDeliveryDay ``day_number``. The index is a 0=Mon…6=Sun
    DayNumberOptions value; a missing year, week or day gives ``None``.
    """
    day_idx = changed_day_number
    if day_idx is None:
        day_idx = delivery_day_number
    try:
        return week_day_to_date(year, delivery_week, day_idx)
    except ValueError, TypeError:
        return None


def share_delivery_date(share_delivery: ShareDelivery) -> _dt.date | None:
    """Resolve the calendar date a ShareDelivery actually happens on.

    Reads the linked Share's ISO ``(year, week)`` plus a day index — an
    explicit ``changed_day_number`` if set, else the delivery_day's
    ``day_number``. Returns ``None`` for a malformed Share row. The model is
    imported for the type checker only, so this stays a pure date helper.
    Single source for the optin, cancellation and billing-regen flows.
    """
    share = share_delivery.share
    return delivery_date_from_fields(
        share.year,
        share.delivery_week,
        share.changed_day_number,
        share.delivery_day.day_number,
    )


class StockCoordinates(NamedTuple):
    """A stock lookup key: ISO ``year``/``week`` plus a 0=Mon…6=Sun ``day_index``."""

    year: int
    week: int
    day_index: int


def previous_day_stock_coordinates(reference_date: _dt.date) -> StockCoordinates:
    """Stock coordinates for the calendar day immediately *before* ``reference_date``.

    Theoretical stock for a given day is read from the close of the prior
    day, so callers consistently need the previous day's ISO coordinates in
    the project's 0=Mon…6=Sun ``day_number`` convention. ``isocalendar``
    yields weekday 1=Mon…7=Sun, hence the ``- 1``; subtracting one calendar
    day first lets it roll the result back across week and year boundaries.
    """
    iso = (reference_date - _dt.timedelta(days=1)).isocalendar()
    return StockCoordinates(year=iso[0], week=iso[1], day_index=iso[2] - 1)


def date_from_order(order: Order | None) -> _dt.date:
    """Return the calendar date for an order's ``(year, delivery_week, day_number)``.

    Falls back to today when ``order`` is ``None`` or its ``day_number`` is
    missing (treated as Monday). Used by tax-rate resolvers and other
    Order-keyed lookups.
    """
    if order is None:
        return timezone.localdate()
    day_index = order.day_number if order.day_number is not None else 0
    return week_day_to_date(order.year, order.delivery_week, day_index)


def coerce_document_date(
    raw: _dt.date | str | None,
    *,
    fallback_date: _dt.date | None = None,
    fallback_order: Order | None = None,
) -> _dt.date | None:
    """Resolve a user-supplied document date.

    Accepts a ``date``/``datetime``, an ISO ``YYYY-MM-DD`` string, or an
    empty/``None`` value. Falls back to ``fallback_date`` (e.g. the
    delivery note's date), then to the order's ``(year, delivery_week,
    day)`` via :func:`week_day_to_date`. Returns ``None`` only as a last
    resort. ``DeliveryNoteReseller.save`` / ``InvoiceReseller.save``
    refuse to persist a document with ``date=None`` and raise
    ``DocumentDateRequired`` — callers should treat a ``None`` return
    here as a sign that something upstream is mis-wired.
    """
    if isinstance(raw, _dt.datetime):
        return raw.date()
    if isinstance(raw, _dt.date):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return _dt.date.fromisoformat(raw.strip())
        except ValueError:
            pass
    if fallback_date:
        return fallback_date
    # ``delivery_week`` is tested for 0, not None: nothing in the database
    # bounds an order's week, and week 0 names no ISO week.
    if (
        fallback_order is not None
        and fallback_order.delivery_week
        and fallback_order.day_number is not None
    ):
        try:
            return week_day_to_date(
                fallback_order.year,
                fallback_order.delivery_week,
                fallback_order.day_number,
            )
        except ValueError, TypeError:
            # TypeError on None / wrong-type inputs, ValueError on a week or day
            # the year doesn't have; everything else (e.g. an unexpected
            # attribute miss) should bubble up.
            pass
    return None


def saturday_of_iso_week(year: int, week: int) -> _dt.date:
    """Return the Saturday of the given ISO week."""
    return Week(year, week).saturday()


def compute_rolled_back_week(
    year: int, delivery_week: int, activity_day: int, delivery_day: int
) -> tuple[int, int]:
    """Return (year, week) for an activity that may fall before the delivery day.

    If ``activity_day > delivery_day`` the activity belongs to the previous
    ISO week.  The rollback is done via ``isoweek.Week`` so it correctly
    handles year boundaries (e.g. week 1 → last week of previous year).
    """
    if activity_day > delivery_day:
        prev = Week(year, delivery_week) - 1
        return prev.year, prev.week
    return year, delivery_week


def make_noon_datetime(year: int, week: int, day: int) -> _dt.datetime:
    """Return an aware datetime at noon on the given ISO year/week/day."""
    dt = _dt.datetime.combine(Week(year, week).day(day), _dt.time(12, 0))
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt


def iso_year_week(d: _dt.date) -> tuple[int, int]:
    """The ISO ``(year, week)`` ``d`` lies in."""
    week = Week.withdate(d)
    return week.year, week.week


def next_iso_week(year: int, week: int) -> tuple[int, int]:
    """ISO ``(year, week)`` immediately after ``(year, week)``, rolling
    correctly across 52/53-week year boundaries (via ``isoweek.Week``)."""
    nxt = Week(year, week) + 1
    return nxt.year, nxt.week


def iso_week_range(year: int, start_week: int, num_weeks: int) -> list[tuple[int, int]]:
    """``num_weeks`` consecutive ISO ``(year, week)`` pairs starting at
    ``(year, start_week)`` inclusive, rolling across year boundaries."""
    start = Week(year, start_week)
    return [((start + i).year, (start + i).week) for i in range(num_weeks)]


def next_monday(d: _dt.date) -> _dt.date:
    """Snap forward to the next Monday (returns ``d`` unchanged if already Monday).

    The project invariant is that ``valid_from`` dates are always Mondays."""
    return d + _dt.timedelta(days=(0 - d.weekday()) % 7)


def next_sunday(d: _dt.date) -> _dt.date:
    """Snap forward to the next Sunday (returns ``d`` unchanged if already Sunday).

    Cancellation / ``valid_until`` effective dates are always Sundays."""
    return d + _dt.timedelta(days=(6 - d.weekday()) % 7)


def previous_monday(d: _dt.date) -> _dt.date:
    """Snap back to the Monday of ``d``'s ISO week (unchanged if already Monday)."""
    return d - _dt.timedelta(days=d.weekday())


def weeks_in_range(
    valid_from: _dt.date | None, valid_until: _dt.date | None
) -> set[tuple[int, int]]:
    """The ISO ``(year, week)`` tuples covered by a whole-week
    ``[valid_from (Monday) … valid_until (Sunday)]`` range."""
    if not valid_from or not valid_until:
        return set()
    weeks: set[tuple[int, int]] = set()
    # Step by day offset rather than advancing a date past the end: a range
    # ending near ``date.max`` (``valid_until=9999-12-31``) makes the final
    # ``+ 7 days`` overflow before the loop condition can stop it.
    for offset in range(0, (valid_until - valid_from).days + 1, 7):
        iso_year, iso_week, _ = (valid_from + _dt.timedelta(days=offset)).isocalendar()
        weeks.add((iso_year, iso_week))
    return weeks
