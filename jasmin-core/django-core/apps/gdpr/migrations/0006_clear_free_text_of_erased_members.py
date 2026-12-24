"""Clear the free text an erasure left on the rows of erased members.

The rejection reasons of a member, their subscriptions, cooperative shares and
loans, and the notes of their cooperative shares are cleared on erasure. Members
erased while those columns weren't are cleaned here: the ones the deletion log
names, and, as its older rows name no member, the ones carrying the erased
member's placeholder name.

The email log of a registration code named the address in
``related_object_id`` too, beyond the recipient column an erasure anonymises.

Irreversible on purpose: the texts must not come back, so the reverse is a no-op.
"""

from django.db import migrations
from django.db.models import Q

# The ``TOMBSTONE`` replacement of a member's names in
# ``apps.gdpr.field_classes``; a migration doesn't import app code.
ERASED_NAME = "Gelöscht"


def clear_free_text(apps, schema_editor):
    DeletionLog = apps.get_model("gdpr", "DeletionLog")
    Member = apps.get_model("commissioning", "Member")

    logged = DeletionLog.objects.exclude(member_pk="").values_list(
        "member_pk", flat=True
    )
    erased = list(
        Member.objects.filter(
            Q(pk__in=list(logged)) | Q(first_name=ERASED_NAME, last_name=ERASED_NAME)
        ).values_list("pk", flat=True)
    )
    Member.objects.filter(pk__in=erased).update(admin_rejection_reason=None)
    for model_name in ("Subscription", "MemberLoan"):
        apps.get_model("commissioning", model_name).objects.filter(
            member_id__in=erased
        ).update(admin_rejection_reason=None)
    apps.get_model("commissioning", "CoopShare").objects.filter(
        member_id__in=erased
    ).update(admin_rejection_reason=None, note=None)

    apps.get_model("notifications", "EmailLog").objects.filter(
        related_object_type="registration"
    ).update(related_object_id="")


class Migration(migrations.Migration):
    dependencies = [
        ("gdpr", "0005_deletion_request_approval_help_text"),
        ("commissioning", "0059_share_article_number_unique_among_active"),
        ("notifications", "0004_background_job_error_code"),
    ]

    operations = [
        migrations.RunPython(clear_free_text, migrations.RunPython.noop),
    ]
