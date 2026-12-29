"""Name the commands of the account review.

The description 0002 gave the row asks for a list of every SuperAdmin without
saying how to get one; ``createsuperadmin --list`` prints it and
``--deactivate`` closes an account.
"""

from django.db import migrations

ACCOUNT_REVIEW_RUNBOOK = (
    "List the super-admin accounts with their state and last sign-in:\n"
    "  docker compose exec backend python manage.py createsuperadmin --list\n"
    "Deactivate one that shouldn't have access anymore (left the project, "
    "role changed):\n"
    "  docker compose exec backend python manage.py createsuperadmin "
    "--deactivate --email <email>\n"
    "Then go through every tenant's users with the admin or office role and "
    "have anyone disabled who shouldn't have access anymore."
)


def _update_runbook(apps, schema_editor):
    OpsChecklistItem = apps.get_model("super_admin", "OpsChecklistItem")
    OpsChecklistItem.objects.filter(kind="user_account_review").update(
        description=ACCOUNT_REVIEW_RUNBOOK
    )


class Migration(migrations.Migration):

    dependencies = [
        ("super_admin", "0010_restore_drill_runbook_media_in_docker"),
    ]

    operations = [
        # Going back keeps this text.
        migrations.RunPython(_update_runbook, migrations.RunPython.noop),
    ]
