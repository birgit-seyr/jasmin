"""Say in the backup key's rotation steps that backups are kept for a year.

The text 0003 gave the row says that monthly backups are kept for good; every
backup is deleted once it is a year old, and with the last one the old key.
"""

from django.db import migrations

BACKUP_KEY_RUNBOOK = (
    "BACKUP_ENCRYPTION_KEY encrypts every database backup, media archive, "
    "copied day of the app log and the off-site copy of the GDPR deletion "
    "ledger. All but the ledger are deleted once they are a year old, so the "
    "old key has to stay in the password manager for a year after the "
    "rotation.\n"
    "  1. Generate the new key and save it next to the old one, both with "
    "the dates they were in use:\n"
    "       openssl rand -hex 32\n"
    "  2. Set BACKUP_ENCRYPTION_KEY in .env, then\n"
    "       docker compose up -d backup\n"
    "     Only the backup container uses it; it takes a backup with the "
    "new key when it starts.\n"
    "  3. Export the new key from the password manager and run "
    "./scripts/restore_drill.sh — it has to decrypt the new backup and "
    "media archive.\n"
    "The off-site copy of the GDPR deletion ledger keeps the old key until "
    "the next erasure changes the ledger, so before deleting the old key "
    "check that the new one opens that copy."
)


def _update_runbook(apps, schema_editor):
    OpsChecklistItem = apps.get_model("super_admin", "OpsChecklistItem")
    OpsChecklistItem.objects.filter(kind="rotate_backup_encryption_key").update(
        description=BACKUP_KEY_RUNBOOK
    )


class Migration(migrations.Migration):

    dependencies = [
        ("super_admin", "0013_restore_drill_runbook_checks_the_keys"),
    ]

    operations = [
        # Going back keeps this text.
        migrations.RunPython(_update_runbook, migrations.RunPython.noop),
    ]
