"""Clean every tenant's stored privacy policy and legal-notice text.

The public privacy and legal-notice pages show both as HTML. They are cleaned
on save; this cleans the ones stored before, so no stored text carries markup
beyond what the rich-text editor produces (a ``<style>`` block, a form, an
image, positioning styles).

Irreversible: what the cleaning drops is gone, so the reverse is a no-op.
"""

from django.db import migrations

from apps.shared.html_sanitizer import sanitize_rich_text

RICH_TEXT_FIELDS = ("privacy_policy_html", "legal_notice_extra_html")


def clean_stored_privacy_and_legal_texts(apps, schema_editor):
    tenant_model = apps.get_model("tenants", "Tenant")
    for tenant in tenant_model.objects.values("pk", *RICH_TEXT_FIELDS).iterator():
        cleaned = {
            field: sanitize_rich_text(tenant[field])
            for field in RICH_TEXT_FIELDS
            if tenant[field]
        }
        changed = {
            field: html for field, html in cleaned.items() if html != tenant[field]
        }
        if changed:
            tenant_model.objects.filter(pk=tenant["pk"]).update(**changed)


class Migration(migrations.Migration):
    dependencies = [
        ("tenants", "0034_longer_phone_number"),
    ]

    operations = [
        migrations.RunPython(
            clean_stored_privacy_and_legal_texts, migrations.RunPython.noop
        ),
    ]
