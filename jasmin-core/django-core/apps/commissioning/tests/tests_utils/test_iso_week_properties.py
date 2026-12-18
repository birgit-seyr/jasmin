"""Properties of the ISO-week helpers, over generated dates and weeks.

Pure date math, no database. The reference is the standard library's own
``date.isocalendar()``; the explicit examples pin 53-week years (2015, 2020 and
2026 have a week 53), which the generated years reach only now and then.
"""

from __future__ import annotations

import datetime as dt

from django.utils import timezone
from hypothesis import example, given, settings
from hypothesis import strategies as st

from apps.commissioning.utils.iso_week_utils import (
    compute_rolled_back_week,
    delivery_date_from_fields,
    iso_week_range,
    iso_year_week,
    make_noon_datetime,
    next_iso_week,
    next_monday,
    next_sunday,
    previous_day_stock_coordinates,
    previous_monday,
    saturday_of_iso_week,
    week_day_to_date,
    weeks_in_range,
)

# Bounded so the suite's runtime barely moves; no example database on disk.
_PROPERTY = settings(max_examples=200, deadline=None, database=None)

_FIRST_YEAR = 1900
_LAST_YEAR = 2199
_ONE_DAY = dt.timedelta(days=1)
_ONE_WEEK = dt.timedelta(days=7)

_DATES = st.dates(
    min_value=dt.date(_FIRST_YEAR, 1, 1), max_value=dt.date(_LAST_YEAR, 12, 31)
)
_YEARS = st.integers(min_value=_FIRST_YEAR, max_value=_LAST_YEAR)
_DAY_INDEXES = st.integers(min_value=0, max_value=6)


def _weeks_in(year: int) -> int:
    """52 or 53: 28 December always lies in the last ISO week of its year."""
    return dt.date(year, 12, 28).isocalendar().week


_YEAR_WEEKS = _YEARS.flatmap(
    lambda year: st.tuples(
        st.just(year), st.integers(min_value=1, max_value=_weeks_in(year))
    )
)


class TestRoundTrips:
    @_PROPERTY
    @given(_YEAR_WEEKS, _DAY_INDEXES)
    @example((2026, 53), 0)
    @example((2026, 53), 6)
    @example((2020, 53), 3)
    def test_a_week_day_lands_in_its_own_iso_week(self, year_week, day_index):
        day = week_day_to_date(*year_week, day_index)
        assert iso_year_week(day) == year_week
        assert day.weekday() == day_index

    @_PROPERTY
    @given(_DATES)
    def test_a_date_is_found_again_from_its_iso_week(self, day):
        assert week_day_to_date(*iso_year_week(day), day.weekday()) == day
        assert iso_year_week(day) == tuple(day.isocalendar())[:2]

    @_PROPERTY
    @given(_DATES)
    def test_the_previous_day_stock_coordinates_name_the_day_before(self, day):
        coordinates = previous_day_stock_coordinates(day)
        assert week_day_to_date(*coordinates) == day - _ONE_DAY

    @_PROPERTY
    @given(_YEAR_WEEKS)
    def test_saturday_is_day_five(self, year_week):
        assert saturday_of_iso_week(*year_week) == week_day_to_date(*year_week, 5)

    @_PROPERTY
    @given(_YEAR_WEEKS, _DAY_INDEXES)
    def test_noon_is_aware_and_on_the_week_day(self, year_week, day_index):
        noon = make_noon_datetime(*year_week, day_index)
        assert timezone.is_aware(noon)
        local = timezone.localtime(noon)
        assert local.date() == week_day_to_date(*year_week, day_index)
        assert (local.hour, local.minute) == (12, 0)


class TestSnapping:
    @_PROPERTY
    @given(_DATES)
    def test_next_monday_is_the_first_monday_on_or_after(self, day):
        monday = next_monday(day)
        assert monday.weekday() == 0
        assert dt.timedelta(0) <= monday - day < _ONE_WEEK
        assert next_monday(monday) == monday

    @_PROPERTY
    @given(_DATES)
    def test_next_sunday_is_the_first_sunday_on_or_after(self, day):
        sunday = next_sunday(day)
        assert sunday.weekday() == 6
        assert dt.timedelta(0) <= sunday - day < _ONE_WEEK
        assert next_sunday(sunday) == sunday

    @_PROPERTY
    @given(_DATES)
    def test_previous_monday_opens_the_iso_week(self, day):
        monday = previous_monday(day)
        assert monday.weekday() == 0
        assert iso_year_week(monday) == iso_year_week(day)
        assert previous_monday(monday) == monday

    @_PROPERTY
    @given(_DATES)
    def test_a_week_runs_from_its_monday_to_its_sunday(self, day):
        assert next_sunday(previous_monday(day)) - previous_monday(day) == 6 * _ONE_DAY


class TestWeekSequences:
    @_PROPERTY
    @given(_YEAR_WEEKS)
    @example((2026, 52))
    @example((2026, 53))
    @example((2025, 52))
    def test_the_next_week_starts_seven_days_later(self, year_week):
        monday = week_day_to_date(*year_week, 0)
        assert next_iso_week(*year_week) == iso_year_week(monday + _ONE_WEEK)

    @_PROPERTY
    @given(_YEARS)
    @example(2026)
    def test_the_last_week_of_a_year_rolls_over_to_week_one(self, year):
        assert next_iso_week(year, _weeks_in(year)) == (year + 1, 1)

    @_PROPERTY
    @given(_YEARS)
    @example(2026)
    @example(2025)
    def test_a_whole_year_of_weeks_is_every_week_of_that_year(self, year):
        weeks = iso_week_range(year, 1, _weeks_in(year))
        assert weeks == [(year, week) for week in range(1, _weeks_in(year) + 1)]

    @_PROPERTY
    @given(_YEAR_WEEKS, st.integers(min_value=0, max_value=120))
    @example((2026, 50), 6)
    def test_a_range_is_consecutive_weeks(self, year_week, num_weeks):
        weeks = iso_week_range(*year_week, num_weeks)
        assert len(weeks) == num_weeks
        assert weeks[:1] == [year_week][:num_weeks]
        for earlier, later in zip(weeks, weeks[1:], strict=False):
            assert next_iso_week(*earlier) == later

    @_PROPERTY
    @given(_DATES, st.integers(min_value=0, max_value=120))
    def test_a_whole_week_range_covers_each_of_its_weeks_once(self, day, num_weeks):
        monday = previous_monday(day)
        sunday = monday + num_weeks * _ONE_WEEK + 6 * _ONE_DAY
        weeks = weeks_in_range(monday, sunday)
        assert len(weeks) == num_weeks + 1
        assert weeks == set(iso_week_range(*iso_year_week(monday), num_weeks + 1))

    @_PROPERTY
    @given(_DATES)
    def test_a_range_without_one_end_covers_no_week(self, day):
        assert weeks_in_range(None, day) == set()
        assert weeks_in_range(day, None) == set()

    @_PROPERTY
    @given(_YEAR_WEEKS, _DAY_INDEXES, _DAY_INDEXES)
    @example((2026, 1), 5, 1)
    @example((2027, 1), 5, 1)
    def test_an_activity_after_the_delivery_day_belongs_to_the_week_before(
        self, year_week, activity_day, delivery_day
    ):
        rolled = compute_rolled_back_week(*year_week, activity_day, delivery_day)
        if activity_day > delivery_day:
            monday = week_day_to_date(*year_week, 0)
            assert rolled == iso_year_week(monday - _ONE_WEEK)
        else:
            assert rolled == year_week


class TestDeliveryDate:
    @_PROPERTY
    @given(_YEAR_WEEKS, st.one_of(st.none(), _DAY_INDEXES), _DAY_INDEXES)
    def test_a_changed_day_takes_precedence_over_the_delivery_day(
        self, year_week, changed_day, delivery_day
    ):
        day_index = delivery_day if changed_day is None else changed_day
        assert delivery_date_from_fields(
            *year_week, changed_day, delivery_day
        ) == week_day_to_date(*year_week, day_index)
