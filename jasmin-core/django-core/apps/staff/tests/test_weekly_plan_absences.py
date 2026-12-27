"""The weekly plan around absences: the grid names each employee's days of
absence, a new shift on one is refused, one planned before the absence stays,
a copied week leaves those days out, and brings back the employees the source
week's absences took out."""

from __future__ import annotations

import pytest
from django.urls import reverse
from rest_framework import status

from apps.staff.models import (
    Absence,
    AbsenceCategory,
    Employee,
    WeeklyPlan,
    WeeklyPlanCategory,
)

pytestmark = pytest.mark.django_db

YEAR = 2031
WEEK = 10


@pytest.fixture()
def field(tenant):
    return WeeklyPlanCategory.objects.create(name="Field", max_lines=3)


@pytest.fixture()
def anna(tenant):
    return Employee.objects.create(short_name_for_weekly_plan="Anna")


def _absent(employee, day, week=WEEK):
    Absence.objects.create(
        year=YEAR,
        week=week,
        day=day,
        employee=employee,
        absence_category=AbsenceCategory.default(),
    )


def _plan(employee, category, day, week=WEEK, row_index=0):
    return WeeklyPlan.objects.create(
        year=YEAR,
        week=week,
        day=day,
        weekly_plan_category=category,
        employee=employee,
        row_index=row_index,
    )


def _save(client, assignments):
    return client.post(
        reverse("weekly_plan-list"),
        {"year": YEAR, "week": WEEK, "assignments": assignments},
        format="json",
    )


def _assignment(employee, category, day, row_index=0):
    return {
        "category_id": category.pk,
        "row_index": row_index,
        "day": day,
        "employee_id": employee.pk,
    }


def test_the_grid_names_each_employees_days_of_absence(api_client, field, anna):
    Employee.objects.create(short_name_for_weekly_plan="Ben")
    _absent(anna, 3)
    _absent(anna, 1)
    _absent(anna, 4, week=WEEK + 1)

    body = api_client.get(
        reverse("weekly_plan-grid"), {"year": YEAR, "week": WEEK}
    ).data

    days = {
        employee["short_name_for_weekly_plan"]: employee["absent_days"]
        for employee in body["employees"]
    }
    assert days == {"Anna": [1, 3], "Ben": []}


def test_a_new_shift_on_a_day_of_absence_is_refused(api_client, field, anna):
    _absent(anna, 2)

    response = _save(api_client, [_assignment(anna, field, 2)])

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.employee_absent"
    assert response.data["details"] == {"employee_id": anna.pk, "day": 2}
    assert not WeeklyPlan.objects.exists()


def test_a_shift_planned_before_the_absence_stays_saveable(api_client, field, anna):
    _plan(anna, field, 2)
    _absent(anna, 2)
    ben = Employee.objects.create(short_name_for_weekly_plan="Ben")

    # The office adds Ben on another day; Anna's earlier shift goes along.
    response = _save(
        api_client,
        [_assignment(anna, field, 2), _assignment(ben, field, 3)],
    )

    assert response.status_code == status.HTTP_200_OK, response.content
    assert WeeklyPlan.objects.filter(employee=anna, day=2).exists()


def test_moving_an_earlier_shift_keeps_it_on_its_day(api_client, field, anna):
    _plan(anna, field, 2, row_index=0)
    _absent(anna, 2)

    response = _save(api_client, [_assignment(anna, field, 2, row_index=1)])

    assert response.status_code == status.HTTP_200_OK, response.content


def test_an_earlier_shift_lets_in_no_second_one_that_day(api_client, field, anna):
    packing = WeeklyPlanCategory.objects.create(name="Packing", max_lines=3)
    _plan(anna, field, 2)
    _absent(anna, 2)

    response = _save(
        api_client,
        [_assignment(anna, field, 2), _assignment(anna, packing, 2)],
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.employee_absent"
    assert WeeklyPlan.objects.filter(employee=anna).count() == 1


def test_a_copied_week_leaves_out_the_days_of_absence(api_client, field, anna):
    _plan(anna, field, 1, week=WEEK - 1)
    _plan(anna, field, 2, week=WEEK - 1)
    _absent(anna, 2)

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK - 1, "to_week": WEEK},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.content
    assert list(WeeklyPlan.objects.filter(week=WEEK).values_list("day", flat=True)) == [
        1
    ]


def _deactivate(employee):
    employee.is_active = False
    employee.save(update_fields=["is_active"])


def test_a_deactivated_employee_gets_no_new_shift(api_client, field, anna):
    _deactivate(anna)

    response = _save(api_client, [_assignment(anna, field, 2)])

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.employee_inactive"
    assert not WeeklyPlan.objects.exists()


def test_a_deactivated_employees_earlier_shift_stays_saveable(api_client, field, anna):
    _plan(anna, field, 2)
    _deactivate(anna)
    ben = Employee.objects.create(short_name_for_weekly_plan="Ben")

    # The office adds Ben on another day; Anna's earlier shift goes along, and
    # a second one for her is refused.
    kept = _save(api_client, [_assignment(anna, field, 2), _assignment(ben, field, 3)])
    one_more = _save(
        api_client,
        [_assignment(anna, field, 2), _assignment(anna, field, 4)],
    )

    assert kept.status_code == status.HTTP_200_OK, kept.content
    assert one_more.status_code == status.HTTP_409_CONFLICT
    assert one_more.data["code"] == "staff.employee_inactive"
    assert WeeklyPlan.objects.filter(employee=anna).count() == 1


def test_a_copied_week_leaves_out_a_deactivated_employee(api_client, field, anna):
    ben = Employee.objects.create(short_name_for_weekly_plan="Ben")
    _plan(anna, field, 1, week=WEEK - 1)
    _plan(ben, field, 2, week=WEEK - 1, row_index=1)
    _deactivate(anna)

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK - 1, "to_week": WEEK},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.content
    assert list(
        WeeklyPlan.objects.filter(week=WEEK).values_list("employee_id", flat=True)
    ) == [ben.pk]


class TestCopyRestoresReturningEmployees:
    """An employee absent on a day of the source week gets back, in the copy,
    the cells they held on that weekday in the latest of the eight weeks before
    it."""

    SOURCE = WEEK - 1

    def _copy(self, client, from_year=YEAR, from_week=SOURCE, to_week=WEEK):
        response = client.post(
            reverse("weekly_plan-copy"),
            {
                "year": YEAR,
                "from_year": from_year,
                "from_week": from_week,
                "to_week": to_week,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK, response.content
        return response.data

    @staticmethod
    def _cells(week=WEEK):
        return set(
            WeeklyPlan.objects.filter(year=YEAR, week=week).values_list(
                "employee__short_name_for_weekly_plan", "day", "row_index"
            )
        )

    def test_an_absent_employee_returns_to_their_usual_cell(
        self, api_client, field, anna
    ):
        _plan(anna, field, 1, week=self.SOURCE - 2, row_index=2)
        _absent(anna, 1, week=self.SOURCE)

        body = self._copy(api_client)

        assert self._cells() == {("Anna", 1, 2)}
        assert body["restored"] == [
            {"employee_id": anna.pk, "day": 1, "category_id": field.pk, "row_index": 2}
        ]
        assert body["not_restored"] == []

    def test_the_latest_week_before_the_source_names_the_cell(
        self, api_client, field, anna
    ):
        _plan(anna, field, 1, week=self.SOURCE - 1, row_index=1)
        _plan(anna, field, 1, week=self.SOURCE - 3, row_index=2)
        _absent(anna, 1, week=self.SOURCE)

        self._copy(api_client)

        assert self._cells() == {("Anna", 1, 1)}

    def test_only_the_days_of_absence_come_back(self, api_client, field, anna):
        for day in (1, 2):
            _plan(anna, field, day, week=self.SOURCE - 1)
        _plan(anna, field, 2, week=self.SOURCE)
        _absent(anna, 1, week=self.SOURCE)

        self._copy(api_client)

        assert self._cells() == {("Anna", 1, 0), ("Anna", 2, 0)}

    def test_an_employee_the_source_week_just_leaves_out_stays_out(
        self, api_client, field, anna
    ):
        _plan(anna, field, 1, week=self.SOURCE - 1)
        ben = Employee.objects.create(short_name_for_weekly_plan="Ben")
        _plan(ben, field, 1, week=self.SOURCE)

        body = self._copy(api_client)

        assert self._cells() == {("Ben", 1, 0)}
        assert body["restored"] == []

    def test_an_employee_absent_in_the_target_week_too_stays_out(
        self, api_client, field, anna
    ):
        _plan(anna, field, 1, week=self.SOURCE - 1)
        _absent(anna, 1, week=self.SOURCE)
        _absent(anna, 1, week=WEEK)

        self._copy(api_client)

        assert self._cells() == set()

    def test_a_cell_more_than_eight_weeks_back_is_not_looked_at(
        self, api_client, field, anna
    ):
        _plan(anna, field, 1, week=self.SOURCE - 9)
        _absent(anna, 1, week=self.SOURCE)

        self._copy(api_client)

        assert self._cells() == set()

    def test_the_eighth_week_back_still_counts(self, api_client, field, anna):
        _plan(anna, field, 1, week=self.SOURCE - 8)
        _absent(anna, 1, week=self.SOURCE)

        self._copy(api_client)

        assert self._cells() == {("Anna", 1, 0)}

    def test_the_look_back_crosses_into_the_year_before(self, api_client, field, anna):
        # 2030 has 52 ISO weeks.
        WeeklyPlan.objects.create(
            year=YEAR - 1,
            week=52,
            day=1,
            weekly_plan_category=field,
            employee=anna,
            row_index=1,
        )
        _absent(anna, 1, week=1)

        self._copy(api_client, from_week=1, to_week=2)

        assert self._cells(week=2) == {("Anna", 1, 1)}

    def test_a_stand_in_keeps_the_cell_and_the_employee_takes_a_free_row(
        self, api_client, field, anna
    ):
        ben = Employee.objects.create(short_name_for_weekly_plan="Ben")
        _plan(anna, field, 1, week=self.SOURCE - 1, row_index=0)
        _plan(ben, field, 1, week=self.SOURCE, row_index=0)
        _absent(anna, 1, week=self.SOURCE)

        body = self._copy(api_client)

        assert self._cells() == {("Ben", 1, 0), ("Anna", 1, 1)}
        assert body["restored"][0]["row_index"] == 1

    def test_each_returning_employee_has_their_own_cell_before_anyone_moves(
        self, api_client, field, anna
    ):
        ben = Employee.objects.create(short_name_for_weekly_plan="Ben")
        carla = Employee.objects.create(short_name_for_weekly_plan="Carla")
        _plan(anna, field, 1, week=self.SOURCE - 1, row_index=0)
        _plan(ben, field, 1, week=self.SOURCE - 1, row_index=1)
        _plan(carla, field, 1, week=self.SOURCE, row_index=0)
        _absent(anna, 1, week=self.SOURCE)
        _absent(ben, 1, week=self.SOURCE)

        self._copy(api_client)

        assert self._cells() == {("Carla", 1, 0), ("Ben", 1, 1), ("Anna", 1, 2)}

    def test_a_full_category_reports_the_cell_instead(self, api_client, anna):
        small = WeeklyPlanCategory.objects.create(name="Small", max_lines=1)
        ben = Employee.objects.create(short_name_for_weekly_plan="Ben")
        _plan(anna, small, 1, week=self.SOURCE - 1)
        _plan(ben, small, 1, week=self.SOURCE)
        _absent(anna, 1, week=self.SOURCE)

        body = self._copy(api_client)

        assert self._cells() == {("Ben", 1, 0)}
        assert body["restored"] == []
        assert body["not_restored"] == [
            {"employee_id": anna.pk, "day": 1, "category_id": small.pk}
        ]

    def test_an_inactive_employee_or_category_brings_nobody_back(
        self, api_client, field, anna
    ):
        closed = WeeklyPlanCategory.objects.create(
            name="Closed", max_lines=3, is_active=False
        )
        ben = Employee.objects.create(short_name_for_weekly_plan="Ben", is_active=False)
        _plan(anna, closed, 1, week=self.SOURCE - 1)
        _plan(ben, field, 1, week=self.SOURCE - 1)
        _absent(anna, 1, week=self.SOURCE)
        _absent(ben, 1, week=self.SOURCE)

        self._copy(api_client)

        assert self._cells() == set()
