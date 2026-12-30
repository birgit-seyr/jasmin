from django.db import migrations


def clear_notes_of_deleted_order_lines(apps, schema_editor):
    """A past day's harvest of a deleted order line keeps its amount without the
    line's note: nothing leads from it to the customer the note is about."""
    theoretical_harvest = apps.get_model("commissioning", "TheoreticalHarvest")
    theoretical_harvest.objects.filter(
        for_order_content=True,
        order_content__isnull=True,
        share_content__isnull=True,
        note__isnull=False,
    ).update(note=None)


class Migration(migrations.Migration):

    dependencies = [
        ("commissioning", "0063_additional_purchase_unique_without_supplier"),
    ]

    operations = [
        migrations.RunPython(
            clear_notes_of_deleted_order_lines, migrations.RunPython.noop
        ),
    ]
