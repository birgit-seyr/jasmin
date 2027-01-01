"""Give the station notices a setting of their own for the suppliers' names.

Every settings version takes the value of the setting for the member pages,
which decides for the notices in the release before, so no farm's notices
change.

A settings version that release still writes after this migration has no value
for the new column and takes the database default: its notices name the
suppliers.

The reverse needs no data step, as removing the column removes its values.
"""

from django.db import migrations, models
from django.db.models import F


def copy_from_the_member_pages_setting(apps, schema_editor):
    settings_model = apps.get_model("tenants", "TenantSettings")
    settings_model.objects.update(
        show_seller_name_on_station_notices=F(
            "show_seller_name_of_share_article_in_share_for_member_on_page"
        )
    )


class Migration(migrations.Migration):

    dependencies = [
        ("tenants", "0035_clean_stored_privacy_and_legal_texts"),
    ]

    operations = [
        migrations.AddField(
            model_name="tenantsettings",
            name="show_seller_name_on_station_notices",
            field=models.BooleanField(db_default=True, default=True),
        ),
        migrations.RunPython(
            copy_from_the_member_pages_setting, migrations.RunPython.noop
        ),
    ]
