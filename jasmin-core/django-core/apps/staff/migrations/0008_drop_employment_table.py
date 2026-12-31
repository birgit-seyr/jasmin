"""Drops the employments table, which 0007 emptied and removed from the model
state.

No reverse: the table held nothing.
"""

from django.db import migrations

BREAKS_PREVIOUS_RELEASE = (
    "0007 emptied the table and removed the model from the state, and every "
    "release since v2026.12.05 runs without it."
)


class Migration(migrations.Migration):
    dependencies = [
        ("staff", "0007_employee_hours_per_week_delete_employment"),
    ]

    operations = [
        migrations.RunSQL(
            sql="DROP TABLE IF EXISTS staff_employment;",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
