"""Say in the restore-drill runbook where the unpacked media need room.

The drill unpacks the media archive in the app's image, into a docker volume,
so it needs room in docker's storage and an existing huey container.
"""

from django.db import migrations

RESTORE_DRILL_RUNBOOK = (
    "Export BACKUP_ENCRYPTION_KEY — paste it from the password manager, "
    "which also proves the stored copy is current — and run\n"
    "  ./scripts/restore_drill.sh\n"
    "It restores the newest backup into a throwaway database through "
    "backups/restore.sh, compares row counts with production, dry-runs the "
    "GDPR erasure replay, restores the backup a second time over that migrated "
    "copy, which it keeps as the replaced database, and unpacks the newest "
    "media archive the way a real restore does; it writes its log to "
    "backups/restore-drills/. Check the room first: docker's storage needs "
    "about two copies of the database plus the decrypted dump and one unpacked "
    "copy of the media. The erasure replay and the media archive are checked "
    "with the huey container's image; without that container the log reports "
    "both as skipped, which means unverified. Mark this item done with the "
    "result and the log's file name in the notes. A failed drill is an "
    "incident: find the cause before you sign off."
)

PREVIOUS_RUNBOOK = (
    "Export BACKUP_ENCRYPTION_KEY — paste it from the password manager, "
    "which also proves the stored copy is current — and run\n"
    "  ./scripts/restore_drill.sh\n"
    "It restores the newest backup into a throwaway database through "
    "backups/restore.sh, compares row counts with production, dry-runs the "
    "GDPR erasure replay, restores the backup a second time over that migrated "
    "copy, which it keeps as the replaced database, and unpacks the newest "
    "media archive; it writes its log to backups/restore-drills/. Check the "
    "room first: docker's storage needs about two copies of the database plus "
    "the decrypted dump, and $TMPDIR one unpacked copy of the media. Mark this "
    "item done with the result and the log's file name in the notes. A failed "
    "drill is an incident: find the cause before you sign off."
)


def _set_runbook(text):
    def update(apps, schema_editor):
        OpsChecklistItem = apps.get_model("super_admin", "OpsChecklistItem")
        OpsChecklistItem.objects.filter(kind="restore_drill").update(description=text)

    return update


class Migration(migrations.Migration):

    dependencies = [
        ("super_admin", "0009_blacklisted_token_blacklisted_at"),
    ]

    operations = [
        # Going back restores the text of the drill that unpacks on the host.
        migrations.RunPython(
            _set_runbook(RESTORE_DRILL_RUNBOOK), _set_runbook(PREVIOUS_RUNBOOK)
        ),
    ]
