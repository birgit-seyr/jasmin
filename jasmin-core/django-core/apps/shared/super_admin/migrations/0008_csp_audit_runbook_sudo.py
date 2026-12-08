"""Run the CSP audit's journalctl with sudo.

On the server, journalctl reads the container logs only as root. The
description 0003 gave the existing row runs it without sudo, so it is
rewritten here.
"""

from django.db import migrations

CSP_AUDIT_RUNBOOK = (
    "Look through the last quarter's CSP violation reports:\n"
    "  sudo journalctl CONTAINER_NAME=jasmin-platform-backend-1 "
    '--since "90 days ago" --grep csp.violation\n'
    "The look-back reaches only as far as journald keeps the container logs. "
    "Every legitimate external source should already be in the policy — "
    "nginx/security_headers.conf for the tenant hosts, "
    "nginx/security_headers_admin.conf for the admin host. Investigate "
    "anything else."
)


def _update_runbook(apps, schema_editor):
    OpsChecklistItem = apps.get_model("super_admin", "OpsChecklistItem")
    OpsChecklistItem.objects.filter(kind="csp_audit").update(
        description=CSP_AUDIT_RUNBOOK
    )


class Migration(migrations.Migration):

    dependencies = [
        ("super_admin", "0007_superadmin_sessions_revoked_at"),
    ]

    operations = [
        # Going back keeps this text: journalctl needs sudo on the server
        # whichever code runs.
        migrations.RunPython(_update_runbook, migrations.RunPython.noop),
    ]
