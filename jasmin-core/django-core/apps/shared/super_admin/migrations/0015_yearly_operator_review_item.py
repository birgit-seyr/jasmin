"""Remind the operator once a year of what goes out of date outside the code.

``custom`` items share their kind, so the row is found by its title too.
"""

from django.db import migrations

KIND = "custom"
TITLE = "Yearly operator review"
INTERVAL_DAYS = 365
DESCRIPTION = (
    "What can go out of date outside the code, once a year:\n"
    "  1. Provider accounts (registrar, Linode, Hetzner, Bunny, GitHub, mail "
    "provider): two-factor login is on, its recovery codes are kept offline, "
    "no unknown user or API token has access, and the domain, the payment "
    "details and the API tokens are renewed or don't run out within the "
    "year.\n"
    "  2. Emergency sheet: call the people on it, correct names and phone "
    "numbers, print it again and hand it over.\n"
    "  3. Lost server: go through the checklist for rebuilding it. The "
    "password manager holds today's .env (compare sha256sum .env), and every "
    "login it needs still works.\n"
    "  4. Provider contracts: an accepted data-processing agreement is on "
    "file for each provider, and the farms' contracts name the same "
    "providers.\n"
    "  5. Bunny settings: every farm's host name is in the pull zone, caching "
    "respects the origin's Cache-Control without an override, logging is off "
    "or anonymized, the origin's certificate is verified. Open one invoice "
    "PDF twice: the cdn-cache header must not say HIT.\n"
    "Note what you changed when you mark it done."
)


def _add_item(apps, schema_editor):
    OpsChecklistItem = apps.get_model("super_admin", "OpsChecklistItem")
    OpsChecklistItem.objects.get_or_create(
        kind=KIND,
        title=TITLE,
        defaults={"interval_days": INTERVAL_DAYS, "description": DESCRIPTION},
    )


def _remove_item(apps, schema_editor):
    OpsChecklistItem = apps.get_model("super_admin", "OpsChecklistItem")
    OpsChecklistItem.objects.filter(kind=KIND, title=TITLE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("super_admin", "0014_backup_key_runbook_backups_kept_a_year"),
    ]

    operations = [
        migrations.RunPython(_add_item, _remove_item),
    ]
