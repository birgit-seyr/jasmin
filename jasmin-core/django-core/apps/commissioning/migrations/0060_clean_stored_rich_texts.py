"""Clean the stored pickup instructions and share size descriptions.

Members see both as HTML. They are cleaned on save; this cleans the ones stored
before, so no stored text carries markup beyond what the rich-text editor
produces (a ``<style>`` block, a form, an image, positioning styles).

Consent documents are left as they are: a body is the text a member agreed to,
kept verbatim with its hash and its PDF.

Irreversible: what the cleaning drops is gone, so the reverse is a no-op.
"""

from django.db import migrations

from apps.shared.html_sanitizer import sanitize_rich_text

RICH_TEXT_FIELDS = (
    ("DeliveryStationDay", "special_instructions"),
    ("ShareTypeVariation", "description"),
)


def clean_stored_rich_texts(apps, schema_editor):
    for model_name, field in RICH_TEXT_FIELDS:
        model = apps.get_model("commissioning", model_name)
        stored = (
            model.objects.exclude(**{f"{field}__isnull": True})
            .exclude(**{field: ""})
            .values_list("pk", field)
        )
        for pk, html in stored.iterator():
            cleaned = sanitize_rich_text(html)
            if cleaned != html:
                model.objects.filter(pk=pk).update(**{field: cleaned})


class Migration(migrations.Migration):
    dependencies = [
        ("commissioning", "0059_share_article_number_unique_among_active"),
    ]

    operations = [
        migrations.RunPython(clean_stored_rich_texts, migrations.RunPython.noop),
    ]
