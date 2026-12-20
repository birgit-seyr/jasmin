"""Drop django-otp's TOTP and recovery-code tables, which 0008 emptied.

The tables are named with the tenant's own schema, so the search path can't
lead the drop to a table of the same name elsewhere. The plugins' rows in
``django_migrations`` stay: a release that still lists the plugins finds its
migrations applied, and it reads none of these tables.
"""

from django.db import migrations

BREAKS_PREVIOUS_RELEASE = (
    "0008 emptied these tables and moved their rows into accounts' own, and no "
    "release since signs in through them. A release that still lists the "
    "plugins cascades a user's deletion into them and would fail on it, but "
    "nothing in the app deletes a user row (an erasure anonymises it); only a "
    "dev seeder does. A rollback to a release before 0008 loses its two-factor "
    "sign-in either way: 0008 already left it no devices."
)

_TABLES = ("otp_static_statictoken", "otp_static_staticdevice", "otp_totp_totpdevice")


def drop_django_otp_tables(apps, schema_editor):
    connection = schema_editor.connection
    schema = connection.ops.quote_name(connection.schema_name)
    with connection.cursor() as cursor:
        cursor.execute(
            "DROP TABLE IF EXISTS "
            + ", ".join(f"{schema}.{connection.ops.quote_name(t)}" for t in _TABLES)
        )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0008_move_two_factor_devices"),
    ]

    operations = [
        # No reverse: the tables held nothing since 0008, and production
        # migrates forward only.
        migrations.RunPython(drop_django_otp_tables, migrations.RunPython.noop),
    ]
