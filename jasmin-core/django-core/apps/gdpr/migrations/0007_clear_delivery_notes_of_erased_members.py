"""Clear the delivery notes an erasure left behind.

The office's note on a delivery ("ill, the neighbour collects") is cleared when
the member is erased. Members erased while it wasn't are cleaned here, found as
in ``0006_clear_free_text_of_erased_members``: the ones the deletion log names,
and the ones carrying the erased member's placeholder name.

Irreversible on purpose: the texts must not come back, so the reverse is a no-op.
"""

from django.db import migrations
from django.db.models import Q

# The ``TOMBSTONE`` replacement of a member's names in
# ``apps.gdpr.field_classes``; a migration doesn't import app code.
ERASED_NAME = "Gelöscht"


def clear_delivery_notes(apps, schema_editor):
    DeletionLog = apps.get_model("gdpr", "DeletionLog")
    Member = apps.get_model("commissioning", "Member")
    ShareDelivery = apps.get_model("commissioning", "ShareDelivery")

    logged = DeletionLog.objects.exclude(member_pk="").values_list(
        "member_pk", flat=True
    )
    erased = Member.objects.filter(
        Q(pk__in=list(logged)) | Q(first_name=ERASED_NAME, last_name=ERASED_NAME)
    ).values_list("pk", flat=True)
    ShareDelivery.objects.filter(subscription__member_id__in=list(erased)).exclude(
        note__isnull=True
    ).update(note=None)


class Migration(migrations.Migration):
    dependencies = [
        ("gdpr", "0006_clear_free_text_of_erased_members"),
        ("commissioning", "0059_share_article_number_unique_among_active"),
    ]

    operations = [
        migrations.RunPython(clear_delivery_notes, migrations.RunPython.noop),
    ]
