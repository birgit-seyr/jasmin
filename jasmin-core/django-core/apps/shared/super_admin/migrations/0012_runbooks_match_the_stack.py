"""Correct three runbooks that name parts the stack doesn't have.

GlitchTip has a Redis of its own and no worker service, the number of encrypted
fields changes with the models, and docker-compose.yml names the Postgres major.
"""

from django.db import migrations

# Phrases, not whole texts: a runbook reworded in the meantime keeps the rest.
CORRECTIONS = [
    # (kind, stale text, current text)
    (
        "rotate_redis_password",
        "it is part of every REDIS_URL",
        "it is part of the app's REDIS_URL",
    ),
    (
        "rotate_redis_password",
        "     (add glitchtip-web glitchtip-worker if they run)\n",
        "",
    ),
    (
        "rotate_field_encryption",
        "(6 fields across 4 models, in the public schema ",
        "(in the public schema ",
    ),
    (
        "postgres_security_upgrade",
        "for a new Postgres 15 advisory",
        "for a new advisory on the Postgres major version docker-compose.yml names",
    ),
]


def _correct_runbooks(apps, schema_editor):
    OpsChecklistItem = apps.get_model("super_admin", "OpsChecklistItem")
    for kind, stale, current in CORRECTIONS:
        for item in OpsChecklistItem.objects.filter(kind=kind):
            item.description = item.description.replace(stale, current)
            item.save(update_fields=["description"])


class Migration(migrations.Migration):

    dependencies = [
        ("super_admin", "0011_account_review_runbook_names_the_command"),
    ]

    operations = [
        # Going back keeps the corrected texts.
        migrations.RunPython(_correct_runbooks, migrations.RunPython.noop),
    ]
