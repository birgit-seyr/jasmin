"""Subscription term ends.

``compute_term_valid_until`` is the backend mirror of the frontend
``computeValidUntil`` (``endOfTerm.ts``), used by the auto-renewal path so a
renewal RE-ANCHORS its term end to an ISO WEEK rather than preserving the
predecessor's raw timedelta. Anchoring to a week (not a fixed +52 weeks / +364
days) keeps the yearly restart week stable across 52- and 53-week ISO years: a
53-week year yields a 53-delivery term instead of silently shifting the next
term's start back by one week.

``effective_term_end`` is where a term really ends once a cancellation is taken
into account; deliveries and planned charge amounts stop there.
``subscriptions_running_on`` is the query for the ones not over by then.
"""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from django.db.models import F, Q
from isoweek import Week

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from ..models import Subscription


def _sunday_before_iso_week(year: int, week: int) -> datetime.date:
    """The Sunday immediately before Monday of ISO ``week`` in ``year`` — a term
    ending the day before that week opens.

    A ``week`` beyond the year's last ISO week (e.g. week 53 in a 52-week year)
    rolls forward into the following year, IDENTICALLY to the frontend dayjs
    construction ``.isoWeek(week).isoWeekday(1).subtract(1, "day")`` (both the
    ``isoweek`` library and dayjs overflow the same way), so create (frontend)
    and renewal (here) stay in lock-step on that rare edge.
    """
    return Week(year, week).monday() - datetime.timedelta(days=1)


def compute_term_valid_until(
    valid_from: datetime.date,
    *,
    end_at_end_of_season: bool,
    end_after_one_year: bool,
    season_start_week: int | None,
) -> datetime.date | None:
    """ISO-week-anchored ``valid_until`` for a term starting on ``valid_from``
    (always a Monday), mirroring the frontend ``computeValidUntil`` season +
    one-year branches. The trial branch is intentionally omitted — renewals are
    never trials (``find_renewable_subscriptions`` excludes ``is_trial``).

    Returns ``None`` when neither mode is configured; the caller then keeps the
    predecessor's term length.
    """
    iso_year, iso_week, _ = valid_from.isocalendar()

    if (
        end_at_end_of_season
        and season_start_week is not None
        and 1 <= int(season_start_week) <= 53
    ):
        season_week = int(season_start_week)
        # Every term ends the day before a season opens: next year's when it
        # starts in or after this year's season week (a renewal starts on the
        # season Monday itself), this year's when it starts before it — a late
        # join into the running season, which then renews with everyone else.
        end_year = iso_year + 1 if iso_week >= season_week else iso_year
        return _sunday_before_iso_week(end_year, season_week)

    if end_after_one_year:
        # Same ISO week, next ISO year, minus a day.
        return _sunday_before_iso_week(iso_year + 1, iso_week)

    return None


def effective_term_end(subscription: Subscription) -> datetime.date | None:
    """The last day ``subscription`` runs: its ``valid_until``, pulled back to
    ``cancelled_effective_at`` when that comes first. ``None`` means open-ended.

    ``cancel_subscription`` truncates ``valid_until`` to the cancellation date,
    so for it the two agree. The member exit's force-end stamps only
    ``cancelled_effective_at`` — a renewal that hasn't started has no Sunday to
    truncate to, and the exit date need not be a Sunday — so there
    ``valid_until`` alone overstates the term. An end before ``valid_from``
    leaves no day at all.
    """
    return term_end(subscription.valid_until, subscription.cancelled_effective_at)


def subscriptions_running_on(on_date: datetime.date) -> QuerySet[Subscription]:
    """Confirmed subscriptions whose term isn't over on ``on_date``, those still
    to start included.

    A cancelled one runs until ``cancelled_effective_at``, which wins over
    ``valid_until`` because a member exit leaves that at the original end. One
    cancelled to a day before it starts never runs. A reject unconfirms, so no
    rejected application is among them.
    """
    from ..models import Subscription

    return Subscription.objects.filter(
        Q(cancelled_effective_at__gte=on_date)
        & Q(cancelled_effective_at__gte=F("valid_from"))
        | Q(cancelled_effective_at__isnull=True)
        & (Q(valid_until__isnull=True) | Q(valid_until__gte=on_date)),
        admin_confirmed=True,
    )


def term_end(
    valid_until: datetime.date | None, cancelled_effective_at: datetime.date | None
) -> datetime.date | None:
    """:func:`effective_term_end` from the two columns, for a query that reads
    values rather than whole rows."""
    ends = [end for end in (valid_until, cancelled_effective_at) if end is not None]
    return min(ends) if ends else None
