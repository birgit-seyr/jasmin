"""Weekly-plan grid operations.

The grid is a dense matrix the client stays dumb about: for each active
``WeeklyPlanCategory`` there are ``max_lines`` rows, each with a cell per weekday
(Mon=0 .. Sun=6) holding at most one employee. The database stores only the
*filled* cells as sparse ``WeeklyPlan`` rows keyed by
``(year, week, day, category, row_index)`` (the model's unique constraint).
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.shared.iso_week_filters import iso_week_bound
from core.db_locks import acquire_advisory_xact_lock

from ..errors import (
    EmployeeAbsent,
    EmployeeInactive,
    EmployeeNotFound,
    InvalidWeeklyPlanAssignment,
    WeeklyPlanCategoryNotFound,
    WeeklyPlanChangedMeanwhile,
    WeeklyPlanCopySourceCategoryInactive,
    WeeklyPlanCopySourceRowsOutOfRange,
    WeeklyPlanCopyTargetNotEmpty,
    WeeklyPlanWeekPast,
)
from ..models import Absence, Employee, WeeklyPlan, WeeklyPlanCategory

# Mon(0) .. Sun(6) — decided for the weekly plan (the model allows 0..6).
WEEKDAYS = range(7)
# The Saturday rows are the Saturday shifts (``saturday_shifts``): a copy
# leaves them out, and a week holding nothing else counts as empty.
SATURDAY = 5
# How many weeks before its source a copy looks back for the usual cells of an
# employee who was absent in the source week.
RESTORE_LOOKBACK_WEEKS = 8


def weekly_plan_lock(year: int, week: int) -> None:
    """Serialise the writes to one week of the weekly plan — a whole-week save,
    a copy into it, a Saturday shift — so two never claim the same row at once,
    and a copy's empty-week check still holds when it writes."""
    acquire_advisory_xact_lock(f"weekly_plan:{year}:{week}")


def refuse_past_week(year: int, week: int) -> None:
    """Refuse a write to a week before the current one. The grid shows a week
    by today's categories and row counts, which may be lowered or switched off
    over past weeks, so a whole-week save there would delete the rows it
    hides."""
    current_year, current_week, _ = timezone.localdate().isocalendar()
    if (year, week) < (current_year, current_week):
        raise WeeklyPlanWeekPast(
            f"Week {week}/{year} of the weekly plan is over.",
            field="week",
            details={"year": year, "week": week},
        )


def _week_rows(year: int, week: int) -> list[Mapping[str, Any]]:
    return list(
        WeeklyPlan.objects.filter(year=year, week=week).values(
            "weekly_plan_category_id", "row_index", "day", "employee_id"
        )
    )


def week_revision(rows: Iterable[Mapping[str, Any]]) -> str:
    """A fingerprint of one week's rows, the ones no grid shows included: a
    whole-week save deletes those too. The grid carries it, and a save that
    names it is refused once the week holds other rows."""
    lines = sorted(
        f"{row['weekly_plan_category_id']}|{row['row_index']}|{row['day']}"
        f"|{row['employee_id']}"
        for row in rows
    )
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def build_week_grid(year: int, week: int) -> dict[str, Any]:
    """Materialize the dense grid for one ISO week.

    Four queries total (categories, filled cells, employees, absences) — no
    N+1. Cells hold the employee **id** (or ``None``); the ``employees`` list
    carries the full row so the client resolves id → label once.
    """
    categories = list(
        WeeklyPlanCategory.objects.filter(is_active=True).order_by("sort_order", "name")
    )

    week_rows = _week_rows(year, week)
    placed: dict[tuple[str, int, int], str] = {}
    for row in week_rows:
        row_index = row["row_index"]
        if row_index is None:  # a row without a grid position shows nowhere
            continue
        placed[(row["weekly_plan_category_id"], row_index, row["day"])] = row[
            "employee_id"
        ]

    category_grids = []
    for category in categories:
        rows = [
            {
                "row_index": row_index,
                "days": {
                    str(day): placed.get((category.id, row_index, day))
                    for day in WEEKDAYS
                },
            }
            for row_index in range(category.max_lines)
        ]
        category_grids.append(
            {
                "id": category.id,
                "name": category.name,
                "max_lines": category.max_lines,
                "rows": rows,
            }
        )

    # The active employees make up the palette. An inactive one who still holds
    # a shift this week comes along, flagged, so the office sees that shift —
    # every save re-sends it — and can remove it.
    employee_rows = (
        Employee.objects.filter(Q(is_active=True) | Q(id__in=set(placed.values())))
        .order_by("short_name_for_weekly_plan")
        .values(
            "id",
            "short_name_for_weekly_plan",
            "first_name",
            "last_name",
            "is_active",
            "hours_per_week",
        )
    )
    # The days each employee is absent: not to be planned on, and a shift
    # planned there before the absence came shows as a conflict.
    absent_days: dict[str, list[int]] = defaultdict(list)
    for employee_id, day in (
        Absence.objects.filter(year=year, week=week)
        .order_by("day")
        .values_list("employee_id", "day")
    ):
        absent_days[employee_id].append(day)
    employees = [
        {**employee, "absent_days": absent_days[employee["id"]]}
        for employee in employee_rows
    ]

    return {
        "year": year,
        "week": week,
        "revision": week_revision(week_rows),
        "categories": category_grids,
        "employees": employees,
    }


@transaction.atomic
def replace_week(
    year: int,
    week: int,
    assignments: list[dict[str, Any]],
    *,
    base_revision: str | None = None,
) -> None:
    """Replace ALL weekly-plan rows for ``(year, week)`` with ``assignments``.

    The client sends the full grid state, so the week is wiped and rebuilt in
    one transaction. ``base_revision`` is the revision of the grid the client
    built that state on: when the week holds other rows by now — a Saturday
    shift, another session's save — the save is refused, as it would delete
    them unseen. Without it the last write wins. Each assignment is validated
    (category + employee exist, ``row_index`` within the category's ``max_lines``,
    no two assignments on the same cell, the employee not absent that day)
    before anything is written.

    An employee planned on a day before an absence was entered there stays
    planned: the grid shows the conflict, and the week has to stay saveable
    until the office resolves it. On an absent day the employee keeps at most
    as many cells as the week held; one more is refused. A deactivated employee
    likewise keeps at most the cells the week held, on whichever days.

    A week before the current one is refused (:func:`refuse_past_week`).
    """
    refuse_past_week(year, week)
    weekly_plan_lock(year, week)
    rows_before = _week_rows(year, week)
    if base_revision is not None and base_revision != week_revision(rows_before):
        raise WeeklyPlanChangedMeanwhile(
            f"Week {week}/{year} of the weekly plan was changed meanwhile.",
            details={"year": year, "week": week},
        )
    category_ids = {a["category_id"] for a in assignments}
    employee_ids = {a["employee_id"] for a in assignments}

    categories = {
        c.id: c for c in WeeklyPlanCategory.objects.filter(id__in=category_ids)
    }
    employee_is_active = dict(
        Employee.objects.filter(id__in=employee_ids).values_list("id", "is_active")
    )
    planned_before = Counter((row["employee_id"], row["day"]) for row in rows_before)
    cells_before = Counter(row["employee_id"] for row in rows_before)
    cells: Counter[str] = Counter()
    absent = set(
        Absence.objects.filter(
            year=year, week=week, employee_id__in=employee_ids
        ).values_list("employee_id", "day")
    )

    seen_cells: set[tuple[str, int, int]] = set()
    planned: Counter[tuple[str, int]] = Counter()
    rows_to_create: list[WeeklyPlan] = []
    for assignment in assignments:
        category = categories.get(assignment["category_id"])
        if category is None:
            raise WeeklyPlanCategoryNotFound(
                f"Unknown weekly-plan category: {assignment['category_id']}",
                field="category_id",
            )
        # ``build_week_grid`` renders active categories only, so a row written
        # into a deactivated one sits at no position the office can see or edit,
        # and the next whole-week replace deletes it. A grid rendered before the
        # category was switched off still posts its cells, so refuse them here
        # rather than store rows nobody can reach.
        if not category.is_active:
            raise InvalidWeeklyPlanAssignment(
                f"Category '{category.name}' is deactivated, so the weekly plan "
                "does not show it. Reactivate it, or drop its assignments.",
                field="category_id",
            )
        employee_id = assignment["employee_id"]
        if employee_id not in employee_is_active:
            raise EmployeeNotFound(
                f"Unknown employee: {employee_id}",
                field="employee_id",
            )
        cells[employee_id] += 1
        if (
            not employee_is_active[employee_id]
            and cells[employee_id] > cells_before[employee_id]
        ):
            raise EmployeeInactive(
                f"Employee {employee_id} is deactivated.", field="employee_id"
            )
        row_index = assignment["row_index"]
        if not 0 <= row_index < category.max_lines:
            raise InvalidWeeklyPlanAssignment(
                f"row_index {row_index} out of range for category "
                f"'{category.name}' (0..{category.max_lines - 1})",
                field="row_index",
            )
        cell = (category.id, row_index, assignment["day"])
        if cell in seen_cells:
            raise InvalidWeeklyPlanAssignment(
                "Two assignments target the same cell "
                f"(category={category.id}, row={row_index}, day={assignment['day']})",
                field="assignments",
            )
        seen_cells.add(cell)
        employee_day = (assignment["employee_id"], assignment["day"])
        planned[employee_day] += 1
        if (
            employee_day in absent
            and planned[employee_day] > planned_before[employee_day]
        ):
            raise EmployeeAbsent(
                f"Employee {assignment['employee_id']} is absent on day "
                f"{assignment['day']}.",
                field="assignments",
                details={
                    "employee_id": assignment["employee_id"],
                    "day": assignment["day"],
                },
            )
        rows_to_create.append(
            WeeklyPlan(
                year=year,
                week=week,
                day=assignment["day"],
                weekly_plan_category=category,
                employee_id=assignment["employee_id"],
                row_index=row_index,
            )
        )

    WeeklyPlan.objects.filter(year=year, week=week).delete()
    WeeklyPlan.objects.bulk_create(rows_to_create)


def weeks_stranded_by_shrink(
    category_id: str, new_max_lines: int
) -> list[dict[str, int]]:
    """ISO weeks from the current one on that hold rows a ``max_lines`` of
    ``new_max_lines`` would hide, oldest first.

    Lowering the count only hides those rows from :func:`build_week_grid`, but
    the grid is a replace-all surface: the client seeds its cell map purely from
    the grid it was served, so the next edit to ANY cell of such a week posts an
    assignment list without the hidden rows and :func:`replace_week` deletes
    them for good. Past weeks stay out of the answer — they are closed
    (:func:`refuse_past_week`), and counting them would leave a long-lived
    category permanently unshrinkable.

    A row with a NULL ``row_index`` sits at no grid position at all, so the
    count it is compared against makes no difference to it; it is not reported.
    """
    # The local date, not the UTC one: east of UTC the two differ for the first
    # hours of a day, and during those hours the UTC date still sits in the week
    # that ended the night before — which would refuse a shrink over a week the
    # office can no longer edit.
    today: date = timezone.localdate()
    current_year, current_week, _ = today.isocalendar()

    stranded = (
        WeeklyPlan.objects.filter(
            weekly_plan_category_id=category_id,
            row_index__gte=new_max_lines,
        )
        .filter(iso_week_bound((current_year, current_week), "gte", week_field="week"))
        .values_list("year", "week")
        .distinct()
        .order_by("year", "week")
    )
    return [{"year": year, "week": week} for year, week in stranded]


def _per_category(
    rows: Iterable[Mapping[str, Any]], *, carry: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    """Collapse ``values()`` rows into one entry per category, each carrying the
    ``row_indexes`` that named it, in the order the query returned them.

    ``carry`` names further category columns to copy onto the entry, given
    without their ``weekly_plan_category__`` prefix. The two callers report
    different reasons and so answer with different keys — only a refusal about
    ``max_lines`` can say what that count is.
    """
    per_category: dict[str, dict[str, Any]] = {}
    for row in rows:
        category_id = row["weekly_plan_category_id"]
        entry = per_category.setdefault(
            category_id,
            {
                "category_id": category_id,
                "category_name": row["weekly_plan_category__name"],
                **{key: row[f"weekly_plan_category__{key}"] for key in carry},
                "row_indexes": [],
            },
        )
        entry["row_indexes"].append(row["row_index"])
    return list(per_category.values())


def rows_in_inactive_categories(year: int, week: int) -> list[dict[str, Any]]:
    """Rows of ``(year, week)`` belonging to a deactivated category, grouped per
    category, categories by name.

    :func:`build_week_grid` renders active categories only, so every row of a
    deactivated category sits at no position the grid shows, whatever its
    ``row_index`` — the category's ``max_lines`` says nothing about those rows
    and is left out of the answer. A NULL ``row_index`` occupies no grid
    position under any category, so it is left out here as everywhere else, and
    so is the Saturday, which a copy never carries.
    """
    hidden = (
        WeeklyPlan.objects.filter(
            year=year,
            week=week,
            weekly_plan_category__is_active=False,
            row_index__isnull=False,
        )
        .exclude(day=SATURDAY)
        .values(
            "weekly_plan_category_id",
            "weekly_plan_category__name",
            "row_index",
        )
        .distinct()
        .order_by("weekly_plan_category__name", "row_index")
    )

    return _per_category(hidden)


def rows_beyond_category_rows(year: int, week: int) -> list[dict[str, Any]]:
    """Rows of ``(year, week)`` in an ACTIVE category, sitting at a ``row_index``
    at or past that category's ``max_lines``, grouped per category, categories by
    name.

    Each row is compared against the count of the category it belongs to, in the
    join, so one category's size never judges another's — and it stays one query.
    A NULL ``row_index`` occupies no grid position at all, so no count applies to
    it and it never matches. A deactivated category is out of scope: no count
    gives its rows a position either, and :func:`rows_in_inactive_categories`
    names them under that reason instead, so no category is reported by both.
    The Saturday is left out, as a copy never carries it.
    """
    offending = (
        WeeklyPlan.objects.filter(
            year=year, week=week, weekly_plan_category__is_active=True
        )
        .exclude(day=SATURDAY)
        .filter(row_index__gte=F("weekly_plan_category__max_lines"))
        .values(
            "weekly_plan_category_id",
            "weekly_plan_category__name",
            "weekly_plan_category__max_lines",
            "row_index",
        )
        .distinct()
        .order_by("weekly_plan_category__name", "row_index")
    )

    return _per_category(offending, carry=("max_lines",))


def _restore_returning_employees(
    to_week_absences: set[tuple[str, int]],
    source: tuple[int, int],
    copies: list[WeeklyPlan],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The cells to give back to the active employees who were absent on a day
    of the ``source`` week and are not absent on it in the target week: the
    cells each held on that weekday in the latest of the
    ``RESTORE_LOOKBACK_WEEKS`` weeks before the source that has them there.

    Only an entered absence brings someone back; an employee the source week
    simply leaves out was taken out on purpose. Nobody is moved: a cell the
    copy already filled — often by a stand-in, whom the office then takes out —
    goes to the next free row of the same category, after every employee has
    had their own cell, and with no row left it is reported instead.

    Returns the restored cells, each with its ``row_index``, and the ones no
    row was left for. ``copies`` are the rows the copy writes, read only.
    """
    source_year, source_week = source
    away = set(
        Absence.objects.filter(
            year=source_year, week=source_week, employee__is_active=True
        )
        .exclude(day=SATURDAY)
        .values_list("employee_id", "day")
    )
    returning = away - to_week_absences - {(row.employee_id, row.day) for row in copies}
    if not returning:
        return [], []

    lookback_start = date.fromisocalendar(source_year, source_week, 1) - timedelta(
        weeks=RESTORE_LOOKBACK_WEEKS
    )
    start_year, start_week, _ = lookback_start.isocalendar()
    history = (
        WeeklyPlan.objects.filter(
            iso_week_bound((start_year, start_week), "gte", week_field="week"),
            iso_week_bound(source, "lt", week_field="week"),
            employee_id__in={employee_id for employee_id, _ in returning},
            weekly_plan_category__is_active=True,
            row_index__lt=F("weekly_plan_category__max_lines"),
        )
        .order_by("-year", "-week", "weekly_plan_category__sort_order", "row_index")
        .values(
            "year",
            "week",
            "employee_id",
            "day",
            "weekly_plan_category_id",
            "weekly_plan_category__max_lines",
            "row_index",
        )
    )
    latest_week: dict[tuple[str, int], tuple[int, int]] = {}
    wanted = []
    for row in history:
        employee_day = (row["employee_id"], row["day"])
        if employee_day not in returning:
            continue
        week = (row["year"], row["week"])
        if latest_week.setdefault(employee_day, week) == week:
            wanted.append(row)

    taken = {(row.weekly_plan_category_id, row.row_index, row.day) for row in copies}
    restored: list[dict[str, Any]] = []
    not_restored: list[dict[str, Any]] = []
    moved_aside = []
    for row in wanted:
        cell: dict[str, Any] = {
            "employee_id": row["employee_id"],
            "day": row["day"],
            "category_id": row["weekly_plan_category_id"],
        }
        if (cell["category_id"], row["row_index"], cell["day"]) in taken:
            moved_aside.append((cell, row["weekly_plan_category__max_lines"]))
        else:
            taken.add((cell["category_id"], row["row_index"], cell["day"]))
            restored.append({**cell, "row_index": row["row_index"]})
    for cell, max_lines in moved_aside:
        free_row = next(
            (
                row_index
                for row_index in range(max_lines)
                if (cell["category_id"], row_index, cell["day"]) not in taken
            ),
            None,
        )
        if free_row is None:
            not_restored.append(cell)
        else:
            taken.add((cell["category_id"], free_row, cell["day"]))
            restored.append({**cell, "row_index": free_row})
    return restored, not_restored


@transaction.atomic
def copy_week(
    year: int, from_week: int, to_week: int, *, from_year: int | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Copy every cell of ``from_week`` of ``from_year`` into an EMPTY
    ``to_week`` of ``year``, leaving out each employee's days of absence in
    ``to_week``, the cells of deactivated employees, and the Saturday: its rows
    are the Saturday shifts, kept on their own page. ``from_year`` is ``year``
    when not given; the year before lets week 1 take the old year's last week.

    An employee absent on a day of the source week gets back the cells they
    usually hold that day (:func:`_restore_returning_employees`). Returns those
    as ``restored``, and as ``not_restored`` the ones no row was left for.

    Refuses if the target week is before the current one
    (:func:`refuse_past_week`), or already holds rows other than Saturday ones
    (would silently merge).

    Refuses too while the source week holds a row past its category's current
    ``max_lines``. Lowering that count is allowed over weeks nobody edits any
    more, so a past week may legitimately carry such rows; the grid renders only
    ``range(max_lines)``, so carrying them into an editable week hides them
    there and the next whole-week replace — which rebuilds the week from the
    cells the client was served — deletes them. Skipping just those rows would
    lose the same data, so the whole copy is refused even when only one of
    several categories is blocking: a partial copy would fill the target week,
    and the retry after raising the count would then hit the target-not-empty
    refusal. All-or-nothing keeps the copy repeatable once the office has acted.

    A row in a deactivated category is refused on the same ground — the grid
    renders active categories only, so that row reaches no position in the
    target week either — under its own code, because the remedy differs:
    switch the category back on, rather than give it more rows.
    """
    source_year = year if from_year is None else from_year
    if (source_year, from_week) == (year, to_week):
        raise InvalidWeeklyPlanAssignment(
            "from_week and to_week must differ", field="to_week"
        )
    refuse_past_week(year, to_week)
    weekly_plan_lock(year, to_week)
    if (
        WeeklyPlan.objects.filter(year=year, week=to_week)
        .exclude(day=SATURDAY)
        .exists()
    ):
        raise WeeklyPlanCopyTargetNotEmpty(
            f"Week {to_week} already has a weekly plan", field="to_week"
        )

    hidden = rows_in_inactive_categories(source_year, from_week)
    if hidden:
        listed = "; ".join(
            "'{name}' rows {rows}".format(
                name=entry["category_name"],
                rows=", ".join(str(index) for index in entry["row_indexes"]),
            )
            for entry in hidden
        )
        raise WeeklyPlanCopySourceCategoryInactive(
            f"Week {from_week} holds weekly-plan rows in deactivated "
            f"categories: {listed}",
            field="from_week",
            details={"categories": hidden},
        )

    blocking = rows_beyond_category_rows(source_year, from_week)
    if blocking:
        listed = "; ".join(
            "'{name}' rows {rows} (max_lines {max_lines})".format(
                name=entry["category_name"],
                rows=", ".join(str(index) for index in entry["row_indexes"]),
                max_lines=entry["max_lines"],
            )
            for entry in blocking
        )
        raise WeeklyPlanCopySourceRowsOutOfRange(
            f"Week {from_week} holds weekly-plan rows beyond the current row "
            f"count of their category: {listed}",
            field="from_week",
            details={"categories": blocking},
        )

    absent = set(
        Absence.objects.filter(year=year, week=to_week).values_list(
            "employee_id", "day"
        )
    )
    copies = [
        WeeklyPlan(
            year=year,
            week=to_week,
            day=row.day,
            weekly_plan_category_id=row.weekly_plan_category_id,
            employee_id=row.employee_id,
            row_index=row.row_index,
        )
        for row in WeeklyPlan.objects.filter(
            year=source_year, week=from_week, employee__is_active=True
        ).exclude(day=SATURDAY)
        if (row.employee_id, row.day) not in absent
    ]
    restored, not_restored = _restore_returning_employees(
        absent, (source_year, from_week), copies
    )
    copies.extend(
        WeeklyPlan(
            year=year,
            week=to_week,
            day=cell["day"],
            weekly_plan_category_id=cell["category_id"],
            employee_id=cell["employee_id"],
            row_index=cell["row_index"],
        )
        for cell in restored
    )
    WeeklyPlan.objects.bulk_create(copies)
    return {"restored": restored, "not_restored": not_restored}
