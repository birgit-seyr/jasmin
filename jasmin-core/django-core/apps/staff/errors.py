"""Domain errors raised by the staff app.

Translated to HTTP responses by ``core.exception_handler`` — viewsets do not
need to catch them. Subclass the closest ``core.errors`` base; add new ones
freely when a new failure mode appears.
"""

from __future__ import annotations

from core.errors import BadRequestError, ConflictError, JasminError, NotFoundError


class StaffError(BadRequestError):
    """Base for any staff-domain validation failure (400)."""

    code = "staff.invalid"


class EmployeeNotFound(NotFoundError):
    """An assignment referenced an employee id that does not exist."""

    code = "staff.employee_not_found"


class WeeklyPlanCategoryNotFound(NotFoundError):
    """An assignment referenced a weekly-plan category id that does not exist."""

    code = "staff.weekly_plan_category_not_found"


class InvalidWeeklyPlanAssignment(BadRequestError):
    """A weekly-plan assignment is malformed — row_index out of the category's
    range, or two assignments target the same (category, row, day) cell."""

    code = "staff.invalid_weekly_plan_assignment"


class WeeklyPlanChangedMeanwhile(ConflictError):
    """A whole-week save built on a grid the week no longer matches: saving it
    would delete what was planned there since. The client reloads the week."""

    code = "staff.weekly_plan_changed_meanwhile"


class WeeklyPlanWeekPast(ConflictError):
    """A week before the current one is closed: no save, no copy into it and no
    Saturday shift. Its plan stays as it was worked, and the grid shows a past
    week by today's categories and row counts, so a save would delete the rows
    those hide."""

    code = "staff.weekly_plan_week_past"


class WeeklyPlanCopyTargetNotEmpty(ConflictError):
    """Copy refused because the target week already holds weekly-plan rows —
    copying would silently merge two plans. Clear the target week first."""

    code = "staff.weekly_plan_copy_target_not_empty"


class WeeklyPlanCopySourceRowsOutOfRange(ConflictError):
    """Copy refused because the source week holds rows at a ``row_index`` at or
    beyond their category's ``max_lines``. Such rows sit at no position the grid
    renders, so copying them into an editable week hides them there and the next
    whole-week replace deletes them. Raise the category's ``max_lines`` or clear
    the rows in the source week."""

    code = "staff.weekly_plan_copy_source_rows_out_of_range"


class WeeklyPlanCopySourceCategoryInactive(ConflictError):
    """Copy refused because the source week holds rows in a category that is
    deactivated. The grid renders active categories only, so every row of such
    a category sits at no position the target week shows and the next
    whole-week replace deletes it. Reactivate the category or clear its rows in
    the source week."""

    code = "staff.weekly_plan_copy_source_category_inactive"


class WeeklyPlanCategoryShrinkBlocked(ConflictError):
    """``max_lines`` cannot be lowered while weekly-plan entries sit in the rows
    that would disappear. Those rows stay in the database, vanish from the grid
    and are still carried along by a week copy, so the lowering is refused until
    they are cleared."""

    code = "staff.weekly_plan_category_shrink_blocked"


class WeeklyPlanCategoryDeactivationBlocked(ConflictError):
    """A weekly-plan category cannot be deactivated while the current week or a
    later one holds entries in it. The week grid shows active categories only
    and rebuilds a whole week on each edit, so the next edit of such a week
    would delete them."""

    code = "staff.weekly_plan_category_deactivation_blocked"


class EmployeeShortNameTaken(BadRequestError):
    """Another employee — active or not — already has this weekly-plan name. The
    weekly plan tells employees apart by it, and a deactivated employee comes
    back with it on reactivation."""

    code = "staff.employee_short_name_taken"


class WeeklyPlanCategorySortOrderTaken(BadRequestError):
    """Another weekly-plan category — active or not — already has this place in
    the order."""

    code = "staff.weekly_plan_category_sort_order_taken"


class AbsenceCategoryNameTaken(BadRequestError):
    """Another absence category — active or not — already has this name."""

    code = "staff.absence_category_name_taken"


class EmployeeInUse(ConflictError):
    """An employee cannot be deleted while weekly-plan cells or absences still
    reference them — a delete would CASCADE all of those away. Deactivate the
    employee instead."""

    code = "staff.employee_in_use"


class WeeklyPlanCategoryInUse(ConflictError):
    """A weekly-plan category cannot be deleted while weekly-plan cells use it
    — a delete would CASCADE them away. Deactivate the category instead."""

    code = "staff.weekly_plan_category_in_use"


class AbsenceCategoryInUse(ConflictError):
    """An absence category cannot be deleted while absences use it — a delete
    would CASCADE them away. Deactivate the category instead."""

    code = "staff.absence_category_in_use"


class AbsenceCategoryDefaultLocked(ConflictError):
    """The default absence category takes every absence no other category
    claims, so it stays: it can be renamed, but not deleted or switched off."""

    code = "staff.absence_category_default_locked"


class AbsenceCategoryNotFound(NotFoundError):
    """An absence referenced a category id that does not exist."""

    code = "staff.absence_category_not_found"


class AbsencesFromHrSystem(ConflictError):
    """The absences of an employee from the HR system come from there; the
    next sync would overwrite any entered here."""

    code = "staff.absences_from_hr_system"


class EmployeeAbsent(ConflictError):
    """An employee can't be planned on a day they are absent. A shift planned
    before the absence was entered stays and shows as a conflict; only new ones
    are refused."""

    code = "staff.employee_absent"


class EmployeeInactive(ConflictError):
    """A deactivated employee gets no new shift; one they still hold can be
    taken away."""

    code = "staff.employee_inactive"


class SaturdayShiftNoPlace(ConflictError):
    """A Saturday shift takes a row in the weekly plan, and no active category
    has one free on that Saturday."""

    code = "staff.saturday_shift_no_place"


class HrSystemNotSetUp(ConflictError):
    """The HR-system sync needs the tenant setting switched on, the address it
    reads from, and an API token."""

    code = "staff.hr_system_not_set_up"


class HrSystemTokenRejected(ConflictError):
    """The HR system refuses the stored token: it is mistyped or revoked, or the
    account bars it, e.g. by an IP restriction."""

    code = "staff.hr_system_token_rejected"


class HrSystemAddressNotAllowed(ConflictError):
    """The sync won't call the HR system's addresses: one isn't ``https`` or
    leads into an internal network, or the two lead to different servers. The
    token travels with every call."""

    code = "staff.hr_system_address_not_allowed"


class HrSystemMassDeactivation(ConflictError):
    """The sync would deactivate more than half of the employees it keeps — the
    mark of a list cut short, such as one read with a token that sees only one
    team. ``details["employees"]`` names them; the office confirms to go on."""

    code = "staff.hr_system_mass_deactivation"


class HrSystemUnavailable(JasminError):
    """The HR system could not be reached or gave no usable answer."""

    code = "staff.hr_system_unavailable"
    http_status = 502


__all__ = [
    "StaffError",
    "EmployeeNotFound",
    "WeeklyPlanCategoryNotFound",
    "InvalidWeeklyPlanAssignment",
    "WeeklyPlanChangedMeanwhile",
    "WeeklyPlanWeekPast",
    "WeeklyPlanCopyTargetNotEmpty",
    "WeeklyPlanCopySourceRowsOutOfRange",
    "WeeklyPlanCopySourceCategoryInactive",
    "WeeklyPlanCategoryShrinkBlocked",
    "EmployeeShortNameTaken",
    "WeeklyPlanCategorySortOrderTaken",
    "AbsenceCategoryNameTaken",
    "EmployeeInUse",
    "WeeklyPlanCategoryInUse",
    "AbsenceCategoryInUse",
    "AbsenceCategoryDefaultLocked",
    "AbsenceCategoryNotFound",
    "AbsencesFromHrSystem",
    "EmployeeAbsent",
    "EmployeeInactive",
    "SaturdayShiftNoPlace",
    "HrSystemNotSetUp",
    "HrSystemTokenRejected",
    "HrSystemAddressNotAllowed",
    "HrSystemMassDeactivation",
    "HrSystemUnavailable",
]
