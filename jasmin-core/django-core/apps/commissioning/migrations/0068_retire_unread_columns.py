"""Removes nine columns nothing acts on from the models, keeping the columns.

A season's ``weeks_without_delivery`` (the pauses are ``DeliveryExceptionPeriod``
rows), an article's second supplier and its units for offers, harvest, packing
boxes and markets, the ``acronym`` of the two delivery days, and an order's
``last_possible_ordering_day`` (the deadline is the order day's).

The columns stay in the database for now: a rollback to an earlier release
still selects and writes them, and a column dropped under that release would
break every query it makes on these tables. Only the model state forgets the
fields here. Dropping the columns is a later migration, once no kept release
reads them any more.

``weeks_without_delivery`` is the only ``NOT NULL`` one. Its default is held in
Python alone, so an insert from this code, which leaves the column out, needs a
database default: the empty array the old default wrote. The others are
nullable and need none.

``seller_2_id`` keeps its foreign key in the database, while the model no longer
protects the reseller it names: the database alone would refuse deleting that
reseller, as a server error. So the column is emptied.

The trigger that protects finalized orders compares the columns whose value an
UPDATE changes. An UPDATE from this code doesn't name
``last_possible_ordering_day``, which keeps its value, so the trigger needs no
rebuild.

The reverse removes the database default and puts the fields back into the
state. A second supplier stays empty.
"""

from django.db import migrations

RETIRED_FIELDS = (
    ("season", "weeks_without_delivery"),
    ("sharearticle", "seller_2"),
    ("sharearticle", "default_offer_unit"),
    ("sharearticle", "default_harvesting_unit"),
    ("sharearticle", "default_packing_boxes_unit"),
    ("sharearticle", "default_market_unit"),
    ("sharesdeliveryday", "acronym"),
    ("ordersdeliveryday", "acronym"),
    ("order", "last_possible_ordering_day"),
)


class Migration(migrations.Migration):
    dependencies = [
        ("commissioning", "0067_drop_retired_columns_and_validate_tour_number"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(model_name=model_name, name=name)
                for model_name, name in RETIRED_FIELDS
            ],
            database_operations=[
                migrations.RunSQL(
                    sql=(
                        "UPDATE commissioning_sharearticle SET seller_2_id = NULL "
                        "WHERE seller_2_id IS NOT NULL;"
                    ),
                    reverse_sql=migrations.RunSQL.noop,
                ),
                migrations.RunSQL(
                    sql=(
                        "ALTER TABLE commissioning_season ALTER COLUMN "
                        "weeks_without_delivery SET DEFAULT '{}';"
                    ),
                    reverse_sql=(
                        "ALTER TABLE commissioning_season ALTER COLUMN "
                        "weeks_without_delivery DROP DEFAULT;"
                    ),
                ),
            ],
        ),
    ]
