"""Validates the tour number's CHECK and drops three columns no model has.

0033 added ``CHECK (tour_number >= 1)`` as ``NOT VALID``, which skips the rows
already stored. ``VALIDATE CONSTRAINT`` checks those too, and fails on a schema
that still holds a station day with tour 0; it comes first, before anything is
dropped.

0032, 0034 and 0044 removed the columns from the model state alone. An index or
CHECK of a column goes with it, and the ``*_finalized_protect`` trigger of the
invoices compares whatever columns a row has, so none of its code names
``document_hash_version``.

No reverse: a dropped column's data can't be restored.
"""

from django.db import migrations

BREAKS_PREVIOUS_RELEASE = (
    "0032, 0034 and 0044 removed the columns from the state, and every release "
    "since v2026.12.05 runs without them."
)

RETIRED_COLUMNS = (
    ("commissioning_offergroup", "is_active"),
    ("commissioning_invoicereseller", "document_hash_version"),
    ("commissioning_sharetypevariation", "average_weight"),
)


class Migration(migrations.Migration):
    dependencies = [
        ("commissioning", "0066_clear_member_bank_details"),
    ]

    operations = [
        migrations.RunSQL(
            sql=(
                "ALTER TABLE commissioning_deliverystationday VALIDATE CONSTRAINT "
                "commissioning_deliverystationday_tour_number_at_least_one;"
            ),
            reverse_sql=migrations.RunSQL.noop,
        ),
        *(
            migrations.RunSQL(
                sql=f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column};",
                reverse_sql=migrations.RunSQL.noop,
            )
            for table, column in RETIRED_COLUMNS
        ),
    ]
