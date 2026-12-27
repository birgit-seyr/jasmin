from rest_framework import serializers

from apps.shared.query_params import IsoWeekBodyMixin

# --------------------------------------------------------------------------- #
# Request payloads
# --------------------------------------------------------------------------- #


class WeeklyPlanAssignmentSerializer(serializers.Serializer):
    """One filled cell in a replace-all payload."""

    category_id = serializers.CharField()
    row_index = serializers.IntegerField(min_value=0)
    day = serializers.IntegerField(min_value=0, max_value=6)
    employee_id = serializers.CharField()


class WeeklyPlanReplaceSerializer(IsoWeekBodyMixin):
    """Whole-week replace-all: the full grid state for one ``(year, week)``."""

    iso_week_fields = {"week": "year"}

    year = serializers.IntegerField(min_value=2000, max_value=2100)
    week = serializers.IntegerField(min_value=1, max_value=53)
    assignments = WeeklyPlanAssignmentSerializer(many=True)
    base_revision = serializers.CharField(
        required=False,
        help_text=(
            "The ``revision`` of the grid the assignments were built on. The "
            "save is refused with ``staff.weekly_plan_changed_meanwhile`` when "
            "the week holds other rows by now; left out, it overwrites them."
        ),
    )


class WeeklyPlanCopySerializer(IsoWeekBodyMixin):
    """Copy the plan of ``from_week`` into an empty ``to_week`` of ``year``."""

    iso_week_fields = {"from_week": "from_year", "to_week": "year"}

    year = serializers.IntegerField(min_value=2000, max_value=2100)
    from_year = serializers.IntegerField(
        min_value=2000,
        max_value=2100,
        required=False,
        help_text="The year of ``from_week``; ``year`` when left out.",
    )
    from_week = serializers.IntegerField(min_value=1, max_value=53)
    to_week = serializers.IntegerField(min_value=1, max_value=53)


# --------------------------------------------------------------------------- #
# Dense-grid response
# --------------------------------------------------------------------------- #


class WeeklyPlanEmployeeSerializer(serializers.Serializer):
    """Palette entry — the client resolves cell employee ids against this list.
    ``is_active`` is false for a deactivated employee who still holds a shift in
    the week: listed so the shift shows, but not offered for new ones."""

    id = serializers.CharField()
    short_name_for_weekly_plan = serializers.CharField()
    first_name = serializers.CharField(allow_null=True)
    last_name = serializers.CharField(allow_null=True)
    is_active = serializers.BooleanField()
    hours_per_week = serializers.IntegerField(allow_null=True)
    absent_days = serializers.ListField(
        child=serializers.IntegerField(),
        help_text=(
            "The weekdays (0 = Monday) the employee is absent: no new shift "
            "there, and one planned before shows as a conflict."
        ),
    )


class WeeklyPlanRowSerializer(serializers.Serializer):
    row_index = serializers.IntegerField()
    # ``{"0": employee_id|null, ... "6": employee_id|null}`` — one entry per weekday.
    days = serializers.DictField(child=serializers.CharField(allow_null=True))


class WeeklyPlanCategoryGridSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    max_lines = serializers.IntegerField()
    rows = WeeklyPlanRowSerializer(many=True)


class WeeklyPlanGridSerializer(serializers.Serializer):
    year = serializers.IntegerField()
    week = serializers.IntegerField()
    revision = serializers.CharField(
        help_text="Changes whenever the week's rows do; a save names it."
    )
    categories = WeeklyPlanCategoryGridSerializer(many=True)
    employees = WeeklyPlanEmployeeSerializer(many=True)


class WeeklyPlanRestoredCellSerializer(serializers.Serializer):
    employee_id = serializers.CharField()
    day = serializers.IntegerField()
    category_id = serializers.CharField()
    row_index = serializers.IntegerField()


class WeeklyPlanNotRestoredCellSerializer(serializers.Serializer):
    employee_id = serializers.CharField()
    day = serializers.IntegerField()
    category_id = serializers.CharField()


class WeeklyPlanCopyResultSerializer(WeeklyPlanGridSerializer):
    """The copied week's grid, and the employees the copy put back: each one
    absent on a day of the source week, and not absent on it now, returns to
    the cells they held on that weekday in the latest of the eight weeks before
    the source that has them there. A cell another employee already holds moves
    to the next free row of its category; ``not_restored`` names the cells no
    row was left for."""

    restored = WeeklyPlanRestoredCellSerializer(many=True)
    not_restored = WeeklyPlanNotRestoredCellSerializer(many=True)
