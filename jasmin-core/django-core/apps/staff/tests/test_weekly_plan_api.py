"""API tests for the weekly-plan grid endpoints (dense GET, replace-all POST,
copy)."""

from __future__ import annotations

from functools import cache
from unittest import mock

import pytest
from django.urls import reverse
from rest_framework import status

from apps.staff.models import Employee, WeeklyPlan, WeeklyPlanCategory
from apps.staff.services.weekly_plan import rows_beyond_category_rows

pytestmark = pytest.mark.django_db

YEAR = 2026
WEEK = 30


@pytest.fixture()
def category(db):
    return WeeklyPlanCategory.objects.create(name="Harvest", max_lines=3)


@pytest.fixture()
def employees(db):
    return [
        Employee.objects.create(short_name_for_weekly_plan="Alice"),
        Employee.objects.create(short_name_for_weekly_plan="Bob"),
    ]


def _assign(category, row_index, day, employee):
    return {
        "category_id": category.id,
        "row_index": row_index,
        "day": day,
        "employee_id": employee.id,
    }


# --------------------------------------------------------------------------- #
# Dense grid GET
# --------------------------------------------------------------------------- #
def test_grid_is_dense(api_client, category, employees):
    response = api_client.get(reverse("weekly_plan-grid"), {"year": YEAR, "week": WEEK})

    assert response.status_code == status.HTTP_200_OK
    body = response.data
    assert body["year"] == YEAR and body["week"] == WEEK
    assert len(body["categories"]) == 1
    grid_cat = body["categories"][0]
    # max_lines rows, each with a cell per weekday Mon..Sun.
    assert len(grid_cat["rows"]) == category.max_lines
    assert set(grid_cat["rows"][0]["days"].keys()) == {str(d) for d in range(7)}
    assert all(v is None for v in grid_cat["rows"][0]["days"].values())
    assert {e["short_name_for_weekly_plan"] for e in body["employees"]} == {
        "Alice",
        "Bob",
    }


def test_grid_carries_each_employees_weekly_hours(api_client, category, employees):
    alice, _ = employees
    alice.hours_per_week = 24
    alice.save()

    response = api_client.get(reverse("weekly_plan-grid"), {"year": YEAR, "week": WEEK})

    hours = {
        employee["short_name_for_weekly_plan"]: employee["hours_per_week"]
        for employee in response.data["employees"]
    }
    assert hours == {"Alice": 24, "Bob": None}


def test_grid_lists_a_deactivated_employee_who_holds_a_shift(
    api_client, category, employees
):
    alice, _ = employees
    retired = Employee.objects.create(
        short_name_for_weekly_plan="Cleo", is_active=False
    )
    Employee.objects.create(short_name_for_weekly_plan="Dora", is_active=False)
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=1,
        weekly_plan_category=category,
        row_index=0,
        employee=retired,
    )

    response = api_client.get(reverse("weekly_plan-grid"), {"year": YEAR, "week": WEEK})

    listed = {
        e["short_name_for_weekly_plan"]: e["is_active"]
        for e in response.data["employees"]
    }
    # Cleo holds a shift this week; Dora, inactive without one, stays out.
    assert listed == {"Alice": True, "Bob": True, "Cleo": False}
    assert response.data["categories"][0]["rows"][0]["days"]["1"] == retired.id
    assert alice.id not in response.data["categories"][0]["rows"][0]["days"].values()


def test_grid_requires_year_and_week(api_client):
    assert (
        api_client.get(reverse("weekly_plan-grid"), {"year": YEAR}).status_code
        == status.HTTP_400_BAD_REQUEST
    )


# --------------------------------------------------------------------------- #
# Replace-all
# --------------------------------------------------------------------------- #
def test_replace_all_persists_and_reflects_in_grid(api_client, category, employees):
    alice, bob = employees
    response = api_client.post(
        reverse("weekly_plan-list"),
        {
            "year": YEAR,
            "week": WEEK,
            "assignments": [
                _assign(category, 0, 0, alice),
                _assign(category, 1, 2, bob),
            ],
        },
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK
    assert WeeklyPlan.objects.filter(year=YEAR, week=WEEK).count() == 2
    # The returned grid already reflects the write.
    grid_cat = response.data["categories"][0]
    assert grid_cat["rows"][0]["days"]["0"] == alice.id
    assert grid_cat["rows"][1]["days"]["2"] == bob.id


def test_replace_all_is_whole_week_replace(api_client, category, employees):
    alice, bob = employees
    api_client.post(
        reverse("weekly_plan-list"),
        {"year": YEAR, "week": WEEK, "assignments": [_assign(category, 0, 0, alice)]},
        format="json",
    )
    # Second write with a different (single) assignment wipes the first.
    api_client.post(
        reverse("weekly_plan-list"),
        {"year": YEAR, "week": WEEK, "assignments": [_assign(category, 2, 5, bob)]},
        format="json",
    )

    rows = WeeklyPlan.objects.filter(year=YEAR, week=WEEK)
    assert rows.count() == 1
    assert rows.first().employee_id == bob.id


def _grid(client):
    return client.get(reverse("weekly_plan-grid"), {"year": YEAR, "week": WEEK}).data


def _save(client, assignments, base_revision):
    return client.post(
        reverse("weekly_plan-list"),
        {
            "year": YEAR,
            "week": WEEK,
            "assignments": assignments,
            "base_revision": base_revision,
        },
        format="json",
    )


def test_a_save_built_on_an_outdated_grid_is_refused(api_client, category, employees):
    alice, bob = employees
    seen = _grid(api_client)["revision"]
    # Someone else plans Bob after the grid was loaded.
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=5,
        weekly_plan_category=category,
        row_index=0,
        employee=bob,
    )

    response = _save(api_client, [_assign(category, 0, 0, alice)], seen)

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.weekly_plan_changed_meanwhile"
    assert list(
        WeeklyPlan.objects.filter(year=YEAR, week=WEEK).values_list(
            "employee_id", flat=True
        )
    ) == [bob.id]


def test_each_save_answers_with_the_revision_the_next_one_names(
    api_client, category, employees
):
    alice, bob = employees
    first = _save(
        api_client, [_assign(category, 0, 0, alice)], _grid(api_client)["revision"]
    )

    second = _save(
        api_client,
        [_assign(category, 0, 0, alice), _assign(category, 1, 2, bob)],
        first.data["revision"],
    )

    assert first.status_code == status.HTTP_200_OK, first.content
    assert second.status_code == status.HTTP_200_OK, second.content
    assert second.data["revision"] != first.data["revision"]
    assert second.data["revision"] == _grid(api_client)["revision"]


def test_the_revision_counts_a_row_no_grid_shows(api_client, category, employees):
    alice, _ = employees
    seen = _grid(api_client)["revision"]
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=1,
        weekly_plan_category=category,
        row_index=category.max_lines,
        employee=alice,
    )

    assert _grid(api_client)["revision"] != seen


def test_same_employee_may_occupy_many_cells(api_client, category, employees):
    alice, _ = employees
    response = api_client.post(
        reverse("weekly_plan-list"),
        {
            "year": YEAR,
            "week": WEEK,
            "assignments": [
                _assign(category, 0, 0, alice),
                _assign(category, 0, 1, alice),
                _assign(category, 1, 0, alice),
            ],
        },
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK
    assert WeeklyPlan.objects.filter(employee=alice).count() == 3


def test_row_index_out_of_range_is_rejected(api_client, category, employees):
    alice, _ = employees
    response = api_client.post(
        reverse("weekly_plan-list"),
        {
            "year": YEAR,
            "week": WEEK,
            "assignments": [_assign(category, 99, 0, alice)],
        },
        format="json",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.data["code"] == "staff.invalid_weekly_plan_assignment"
    # Nothing persisted (validation is before the write, in one transaction).
    assert not WeeklyPlan.objects.filter(year=YEAR, week=WEEK).exists()


def test_assignment_into_a_deactivated_category_is_rejected(
    api_client, category, employees
):
    """The grid renders active categories only, so a row written into a
    deactivated one would sit where nobody can see or edit it — and the next
    whole-week replace would delete it. A browser holding a grid rendered
    before the category was switched off still posts its cells."""
    alice, _ = employees
    category.is_active = False
    category.save(update_fields=["is_active"])

    response = api_client.post(
        reverse("weekly_plan-list"),
        {
            "year": YEAR,
            "week": WEEK,
            "assignments": [_assign(category, 0, 0, alice)],
        },
        format="json",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
    assert response.data["code"] == "staff.invalid_weekly_plan_assignment"
    assert response.data["field"] == "category_id"
    assert "Harvest" in response.data["message"]
    assert not WeeklyPlan.objects.filter(year=YEAR, week=WEEK).exists()


def test_duplicate_cell_is_rejected(api_client, category, employees):
    alice, bob = employees
    response = api_client.post(
        reverse("weekly_plan-list"),
        {
            "year": YEAR,
            "week": WEEK,
            "assignments": [
                _assign(category, 0, 0, alice),
                _assign(category, 0, 0, bob),
            ],
        },
        format="json",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.data["code"] == "staff.invalid_weekly_plan_assignment"


def test_unknown_employee_is_rejected(api_client, category):
    response = api_client.post(
        reverse("weekly_plan-list"),
        {
            "year": YEAR,
            "week": WEEK,
            "assignments": [
                {
                    "category_id": category.id,
                    "row_index": 0,
                    "day": 0,
                    "employee_id": "nonexistent",
                }
            ],
        },
        format="json",
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.data["code"] == "staff.employee_not_found"


# --------------------------------------------------------------------------- #
# Copy
# --------------------------------------------------------------------------- #
def test_copy_into_empty_week(api_client, category, employees):
    alice, _ = employees
    api_client.post(
        reverse("weekly_plan-list"),
        {"year": YEAR, "week": WEEK, "assignments": [_assign(category, 0, 0, alice)]},
        format="json",
    )

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK
    assert WeeklyPlan.objects.filter(year=YEAR, week=WEEK + 1).count() == 1
    assert response.data["categories"][0]["rows"][0]["days"]["0"] == alice.id


def test_copy_into_nonempty_week_conflicts(api_client, category, employees):
    alice, bob = employees
    api_client.post(
        reverse("weekly_plan-list"),
        {"year": YEAR, "week": WEEK, "assignments": [_assign(category, 0, 0, alice)]},
        format="json",
    )
    api_client.post(
        reverse("weekly_plan-list"),
        {
            "year": YEAR,
            "week": WEEK + 1,
            "assignments": [_assign(category, 0, 0, bob)],
        },
        format="json",
    )

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
        format="json",
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.weekly_plan_copy_target_not_empty"
    # The target's own plan is untouched.
    assert WeeklyPlan.objects.get(year=YEAR, week=WEEK + 1).employee_id == bob.id


def test_copy_carries_the_last_rendered_row(api_client, category, employees):
    alice, _ = employees
    # row_index max_lines - 1 is the last row the grid renders — it copies.
    api_client.post(
        reverse("weekly_plan-list"),
        {
            "year": YEAR,
            "week": WEEK,
            "assignments": [_assign(category, category.max_lines - 1, 3, alice)],
        },
        format="json",
    )

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK
    copied = WeeklyPlan.objects.get(year=YEAR, week=WEEK + 1)
    assert copied.row_index == category.max_lines - 1
    assert copied.employee_id == alice.id


def test_copy_refuses_source_rows_past_the_category_row_count(
    api_client, category, employees
):
    alice, _ = employees
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=0,
    )
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=1,
        weekly_plan_category=category,
        employee=alice,
        row_index=2,
    )
    # The count drops under the second row, which the shrink guard allows once
    # the week holding it is past.
    category.max_lines = 2
    category.save(update_fields=["max_lines"])

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
        format="json",
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.weekly_plan_copy_source_rows_out_of_range"
    assert response.data["field"] == "from_week"
    assert response.data["details"]["categories"] == [
        {
            "category_id": category.id,
            "category_name": "Harvest",
            "max_lines": 2,
            "row_indexes": [2],
        }
    ]
    # Neither week moved: the target stays empty and the source keeps both rows.
    assert not WeeklyPlan.objects.filter(year=YEAR, week=WEEK + 1).exists()
    assert WeeklyPlan.objects.filter(year=YEAR, week=WEEK).count() == 2


def test_one_blocking_category_refuses_the_whole_copy(api_client, category, employees):
    alice, _ = employees
    fitting = WeeklyPlanCategory.objects.create(name="Packing", max_lines=4)
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=0,
        weekly_plan_category=fitting,
        employee=alice,
        row_index=3,
    )
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=2,
    )
    category.max_lines = 1
    category.save(update_fields=["max_lines"])

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
        format="json",
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    blocked = response.data["details"]["categories"]
    assert [entry["category_id"] for entry in blocked] == [category.id]
    # The category that fits is not copied either — a partial copy would fill
    # the target week and block the retry.
    assert not WeeklyPlan.objects.filter(year=YEAR, week=WEEK + 1).exists()


def test_copy_refuses_source_rows_in_a_deactivated_category(
    api_client, category, employees
):
    alice, _ = employees
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=0,
    )
    category.is_active = False
    category.save(update_fields=["is_active"])

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
        format="json",
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.weekly_plan_copy_source_category_inactive"
    assert response.data["field"] == "from_week"
    # No max_lines in the entry: the remedy is switching the category back on,
    # and a row count the grid never reaches would only misdirect.
    assert response.data["details"]["categories"] == [
        {
            "category_id": category.id,
            "category_name": "Harvest",
            "row_indexes": [0],
        }
    ]
    # Neither week moved.
    assert not WeeklyPlan.objects.filter(year=YEAR, week=WEEK + 1).exists()
    assert WeeklyPlan.objects.filter(year=YEAR, week=WEEK).count() == 1


def test_a_deactivated_category_is_named_over_its_row_count(
    api_client, category, employees
):
    alice, _ = employees
    # The row is past the category's count AND in a switched-off category. Only
    # the deactivation is reported: raising the count of a category the grid
    # does not render shows nothing.
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=5,
    )
    category.is_active = False
    category.save(update_fields=["is_active"])

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
        format="json",
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.weekly_plan_copy_source_category_inactive"
    assert [
        entry["category_id"] for entry in response.data["details"]["categories"]
    ] == [category.id]


def test_copy_ignores_a_deactivated_category_holding_no_rows(
    api_client, category, employees
):
    alice, _ = employees
    WeeklyPlanCategory.objects.create(name="Retired", max_lines=2, is_active=False)
    api_client.post(
        reverse("weekly_plan-list"),
        {"year": YEAR, "week": WEEK, "assignments": [_assign(category, 0, 0, alice)]},
        format="json",
    )

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK
    assert WeeklyPlan.objects.filter(year=YEAR, week=WEEK + 1).count() == 1


def test_the_row_count_refusal_leaves_deactivated_categories_alone(
    tenant, category, employees
):
    # Called directly: each of the two refusals owns its categories, so the
    # office is never told to raise a row count on a category the grid does not
    # render. The copy endpoint reaches this one second, so the partition is
    # only visible from here.
    alice, _ = employees
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=5,
    )
    category.is_active = False
    category.save(update_fields=["is_active"])

    assert rows_beyond_category_rows(YEAR, WEEK) == []


def test_copy_carries_a_row_with_no_row_index(api_client, category, employees):
    """Characterisation of the NULL ``row_index`` policy, not a copy guard.

    A row with no ``row_index`` sits at no grid position under any category, so
    neither copy refusal looks at it — in an active category and in a
    deactivated one alike — and the copy carries it along. Whether such a row
    should block the copy instead is a policy call; this test states the one in
    force, so changing it is a deliberate act rather than an accident.
    """
    alice, bob = employees
    switched_off = WeeklyPlanCategory.objects.create(
        name="Retired", max_lines=2, is_active=False
    )
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=None,
    )
    WeeklyPlan.objects.create(
        year=YEAR,
        week=WEEK,
        day=0,
        weekly_plan_category=switched_off,
        employee=bob,
        row_index=None,
    )

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK
    assert WeeklyPlan.objects.filter(year=YEAR, week=WEEK + 1).count() == 2


def test_copy_same_week_is_rejected(api_client, category):
    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_week": WEEK, "to_week": WEEK},
        format="json",
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST


def test_copy_takes_the_last_week_of_the_year_before(api_client, category, employees):
    alice, _ = employees
    WeeklyPlan.objects.create(
        year=YEAR,
        week=53,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=0,
    )

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR + 1, "from_year": YEAR, "from_week": 53, "to_week": 1},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.content
    assert list(
        WeeklyPlan.objects.filter(year=YEAR + 1, week=1).values_list(
            "employee_id", "day"
        )
    ) == [(alice.id, 0)]


# --------------------------------------------------------------------------- #
# Past weeks are closed (the suite's clock stands in week 15 of 2026)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(("year", "week"), [(2026, 14), (2025, 52)])
def test_saving_a_past_week_is_refused_and_keeps_its_rows(
    api_client, category, employees, year, week
):
    alice, bob = employees
    WeeklyPlan.objects.create(
        year=year,
        week=week,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=0,
    )

    response = api_client.post(
        reverse("weekly_plan-list"),
        {"year": year, "week": week, "assignments": [_assign(category, 1, 2, bob)]},
        format="json",
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.weekly_plan_week_past"
    assert list(
        WeeklyPlan.objects.filter(year=year, week=week).values_list("employee_id")
    ) == [(alice.id,)]


def test_saving_the_current_week_goes_through(api_client, category, employees):
    alice, _ = employees

    response = api_client.post(
        reverse("weekly_plan-list"),
        {"year": 2026, "week": 15, "assignments": [_assign(category, 0, 0, alice)]},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.content


def test_copying_into_a_past_week_is_refused(api_client, category, employees):
    alice, _ = employees
    WeeklyPlan.objects.create(
        year=2026,
        week=15,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=0,
    )

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": 2026, "from_week": 15, "to_week": 14},
        format="json",
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.data["code"] == "staff.weekly_plan_week_past"
    assert not WeeklyPlan.objects.filter(year=2026, week=14).exists()


def test_a_past_week_can_still_be_copied_from(api_client, category, employees):
    alice, _ = employees
    WeeklyPlan.objects.create(
        year=2026,
        week=14,
        day=0,
        weekly_plan_category=category,
        employee=alice,
        row_index=0,
    )

    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": 2026, "from_week": 14, "to_week": 15},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.content
    assert WeeklyPlan.objects.filter(year=2026, week=15, employee=alice).exists()


def test_the_same_week_number_of_another_year_may_be_copied(api_client, category):
    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": YEAR, "from_year": YEAR - 1, "from_week": WEEK, "to_week": WEEK},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.content


def test_saving_week_53_of_a_52_week_year_is_refused(api_client, category):
    response = api_client.post(
        reverse("weekly_plan-list"),
        {"year": 2027, "week": 53, "assignments": []},
        format="json",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.data["field"] == "week"


def test_saving_week_53_of_a_53_week_year_is_accepted(api_client, category):
    response = api_client.post(
        reverse("weekly_plan-list"),
        {"year": 2026, "week": 53, "assignments": []},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.content


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"year": 2027, "from_week": 52, "to_week": 53}, "to_week"),
        ({"year": 2027, "from_week": 53, "to_week": 1}, "from_week"),
        ({"year": 2028, "from_year": 2027, "from_week": 53, "to_week": 1}, "from_week"),
    ],
)
def test_copying_a_week_its_year_does_not_have_is_refused(api_client, body, field):
    response = api_client.post(reverse("weekly_plan-copy"), body, format="json")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.data["field"] == field


def test_copy_takes_week_53_of_a_53_week_year(api_client, category):
    response = api_client.post(
        reverse("weekly_plan-copy"),
        {"year": 2027, "from_year": 2026, "from_week": 53, "to_week": 1},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.content


def test_copy_and_save_lock_the_week_they_write(api_client, category):
    with mock.patch("apps.staff.services.weekly_plan.weekly_plan_lock") as lock:
        api_client.post(
            reverse("weekly_plan-copy"),
            {"year": YEAR, "from_week": WEEK, "to_week": WEEK + 1},
            format="json",
        )
        api_client.post(
            reverse("weekly_plan-list"),
            {"year": YEAR, "week": WEEK, "assignments": []},
            format="json",
        )

    assert lock.call_args_list == [mock.call(YEAR, WEEK + 1), mock.call(YEAR, WEEK)]


# --------------------------------------------------------------------------- #
# Documented statuses
# --------------------------------------------------------------------------- #
@cache
def _documented_statuses(path: str) -> frozenset[str]:
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    return frozenset(schema["paths"][path]["post"]["responses"])


def test_the_save_documents_the_statuses_it_answers():
    documented = _documented_statuses("/api/staff/weekly_plan/")

    assert documented == {"200", "400", "401", "403", "404", "409"}


def test_the_copy_documents_the_statuses_it_answers():
    documented = _documented_statuses("/api/staff/weekly_plan/copy/")

    assert documented == {"200", "400", "401", "403", "409"}


# --------------------------------------------------------------------------- #
# Permissions
# --------------------------------------------------------------------------- #
def test_member_only_user_cannot_read_grid(member_user):
    from rest_framework.test import APIClient

    client = APIClient()
    client.force_authenticate(user=member_user)
    response = client.get(reverse("weekly_plan-grid"), {"year": YEAR, "week": WEEK})
    assert response.status_code == status.HTTP_403_FORBIDDEN
