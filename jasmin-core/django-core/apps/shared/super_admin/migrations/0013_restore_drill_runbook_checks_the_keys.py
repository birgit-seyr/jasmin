"""Have the restore-drill runbook check the keys kept off the server.

The drill decrypts the restored values and verifies the invoice hashes with the
keys it is given, so the runbook asks for all three from the password manager.
"""

from django.db import migrations

# Phrases, not whole texts: a runbook reworded in the meantime keeps the rest.
CORRECTIONS = [
    # (kind, stale text, current text)
    (
        "restore_drill",
        "Export BACKUP_ENCRYPTION_KEY — paste it from the password manager, "
        "which also proves the stored copy is current — and run\n"
        "  ./scripts/restore_drill.sh\n",
        "Paste the three keys from the password manager, which proves that the "
        "copies kept off the server open a backup:\n"
        "  ( read -rsp 'BACKUP_ENCRYPTION_KEY: ' BACKUP_ENCRYPTION_KEY; echo\n"
        "    read -rsp 'FIELD_ENCRYPTION_KEY: ' OFFSERVER_FIELD_ENCRYPTION_KEY; "
        "echo\n"
        "    read -rsp 'INVOICE_HASH_KEY: ' OFFSERVER_INVOICE_HASH_KEY; echo\n"
        "    export BACKUP_ENCRYPTION_KEY OFFSERVER_FIELD_ENCRYPTION_KEY "
        "OFFSERVER_INVOICE_HASH_KEY\n"
        "    ./scripts/restore_drill.sh )\n",
    ),
    (
        "restore_drill",
        "dry-runs the GDPR erasure replay, restores",
        "dry-runs the GDPR erasure replay, decrypts every encrypted value and "
        "verifies every invoice hash with those keys, restores",
    ),
    (
        "restore_drill",
        "The erasure replay and the media archive are checked with the huey "
        "container's image; without that container the log reports both as "
        "skipped",
        "The erasure replay, the keys and the media archive are checked with "
        "the huey container's image; without that container the log reports "
        "them as skipped",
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
        ("super_admin", "0012_runbooks_match_the_stack"),
    ]

    operations = [
        # Going back keeps the corrected texts.
        migrations.RunPython(_correct_runbooks, migrations.RunPython.noop),
    ]
