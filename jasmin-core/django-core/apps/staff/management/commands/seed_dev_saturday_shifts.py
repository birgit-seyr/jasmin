"""Give every week of a dev tenant's year a Saturday shift.

Runs inside one tenant schema:

    python manage.py tenant_command seed_dev_saturday_shifts --schema=test

Every ISO week of the current year that has no Saturday row in the weekly plan
gets two employees on its Saturday, every third week three, taken in turns over
the active employees, so the Saturday-shift page and its year PDF are full. An
employee absent on that Saturday is passed over. The shifts go through the
Saturday-shift service, so they land where the page would put them.

Where the tenant has no active employee or no active weekly-plan category, a
few of each are created first.

Idempotent: a week that already has a Saturday row is left as it is. Nothing
is deleted.

Dev only: refuses to run when ``DEBUG`` is False.
"""

from __future__ import annotations

from itertools import cycle
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.shared.query_params import weeks_in_iso_year
from apps.staff.errors import EmployeeAbsent, SaturdayShiftNoPlace
from apps.staff.models import Employee, WeeklyPlan, WeeklyPlanCategory
from apps.staff.services.saturday_shifts import set_saturday_shift
from apps.staff.services.weekly_plan import SATURDAY

FALLBACK_EMPLOYEES = ("Anna", "Ben", "Carla", "David", "Emil", "Frieda")
FALLBACK_CATEGORY = ("Hofdienst", 4)
SHIFT_SIZE = 2
LARGER_SHIFT_SIZE = 3
LARGER_SHIFT_EVERY_WEEKS = 3


class Command(BaseCommand):
    help = "Seed a Saturday shift into every week of a dev tenant's year."

    def handle(self, *args: Any, **opts: Any) -> None:
        if not settings.DEBUG:
            raise CommandError(
                "seed_dev_saturday_shifts is a development helper and refuses to "
                "run with DEBUG=False."
            )
        year = timezone.localdate().isocalendar().year
        with transaction.atomic():
            employee_ids = _active_employee_ids()
            _ensure_category()
            shifts, weeks = _seed_shifts(year, employee_ids)
        self.stdout.write(
            self.style.SUCCESS(
                f"Saturday shifts {year}: {shifts} new across {weeks} weeks"
            )
        )


def _active_employee_ids() -> list[str]:
    if not Employee.objects.filter(is_active=True).exists():
        Employee.objects.bulk_create(
            Employee(short_name_for_weekly_plan=name, first_name=name)
            for name in FALLBACK_EMPLOYEES
        )
    return list(
        Employee.objects.filter(is_active=True)
        .order_by("short_name_for_weekly_plan")
        .values_list("pk", flat=True)
    )


def _ensure_category() -> None:
    if not WeeklyPlanCategory.objects.filter(is_active=True).exists():
        name, max_lines = FALLBACK_CATEGORY
        WeeklyPlanCategory.objects.create(name=name, max_lines=max_lines)


def _seed_shifts(year: int, employee_ids: list[str]) -> tuple[int, int]:
    """Shifts for the weeks of ``year`` without a Saturday row; returns how many
    shifts were set and in how many weeks."""
    planned_weeks = set(
        WeeklyPlan.objects.filter(year=year, day=SATURDAY).values_list(
            "week", flat=True
        )
    )
    turns = cycle(employee_ids)
    shifts = weeks = 0
    for week in range(1, weeks_in_iso_year(year) + 1):
        if week in planned_weeks:
            continue
        wanted = (
            LARGER_SHIFT_SIZE if week % LARGER_SHIFT_EVERY_WEEKS == 0 else SHIFT_SIZE
        )
        set_in_week = 0
        for _ in employee_ids:
            if set_in_week == wanted:
                break
            try:
                set_saturday_shift(
                    year, week, next(turns), on_duty=True, past_weeks_too=True
                )
            except EmployeeAbsent:
                continue
            except SaturdayShiftNoPlace:
                break
            set_in_week += 1
        shifts += set_in_week
        weeks += int(set_in_week > 0)
    return shifts, weeks
