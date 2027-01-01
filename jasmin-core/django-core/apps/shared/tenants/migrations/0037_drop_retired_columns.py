"""Drops seven columns no model has: six settings nothing acts on and the tenant's
own ``days_until_payment_due``.

0022, 0028 and 0029 removed them from the model state alone.

A new farm runs every commissioning migration on its own schema, with the models
of that time, while these shared tables already lack the columns. So a
commissioning migration may read a tenant or its settings only by the columns it
needs, as 0039 does, never as a whole row.

No reverse: a dropped column's data can't be restored.
"""

from django.db import migrations

BREAKS_PREVIOUS_RELEASE = (
    "0022, 0028 and 0029 removed the columns from the state. The release before, "
    "v2027.01.01, runs without them, and its commissioning migration 0039 creates "
    "a farm without reading them."
)

RETIRED_COLUMNS = (
    ("tenants_tenantsettings", "require_admin_approval_for_gdpr_deletion"),
    ("tenants_tenantsettings", "uses_pledge_round"),
    ("tenants_tenantsettings", "allows_share_type_variation_change"),
    ("tenants_tenantsettings", "max_share_type_variation_changes"),
    ("tenants_tenantsettings", "early_payment_discount_percent"),
    ("tenants_tenantsettings", "early_payment_discount_days"),
    ("tenants_tenant", "days_until_payment_due"),
)


class Migration(migrations.Migration):
    dependencies = [
        ("tenants", "0036_tenantsettings_show_seller_name_on_station_notices"),
    ]

    operations = [
        migrations.RunSQL(
            sql=f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column};",
            reverse_sql=migrations.RunSQL.noop,
        )
        for table, column in RETIRED_COLUMNS
    ]
