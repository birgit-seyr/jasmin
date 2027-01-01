"""Drops eleven columns no model has.

0066 and 0068 removed them from the model state alone: a member record's own
bank details, a season's weeks without delivery, an article's second supplier
and four of its units, the abbreviation of the two delivery days, and an order's
own last ordering day.

The foreign key and the index of ``seller_2_id`` go with the column. The
``commissioning_order_finalized_protect`` trigger compares whatever columns a row
has, so none of its code names ``last_possible_ordering_day``.

No reverse: a dropped column's data can't be restored.
"""

from django.db import migrations

BREAKS_PREVIOUS_RELEASE = (
    "0066 and 0068 removed the columns from the state, and the release before, "
    "v2027.01.01, runs without them."
)

RETIRED_COLUMNS = (
    ("commissioning_member", "iban"),
    ("commissioning_member", "account_owner"),
    ("commissioning_season", "weeks_without_delivery"),
    ("commissioning_sharearticle", "seller_2_id"),
    ("commissioning_sharearticle", "default_offer_unit"),
    ("commissioning_sharearticle", "default_harvesting_unit"),
    ("commissioning_sharearticle", "default_packing_boxes_unit"),
    ("commissioning_sharearticle", "default_market_unit"),
    ("commissioning_sharesdeliveryday", "acronym"),
    ("commissioning_ordersdeliveryday", "acronym"),
    ("commissioning_order", "last_possible_ordering_day"),
)


class Migration(migrations.Migration):
    dependencies = [
        ("commissioning", "0069_additional_amounts_unique_per_storage"),
    ]

    operations = [
        migrations.RunSQL(
            sql=f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column};",
            reverse_sql=migrations.RunSQL.noop,
        )
        for table, column in RETIRED_COLUMNS
    ]
