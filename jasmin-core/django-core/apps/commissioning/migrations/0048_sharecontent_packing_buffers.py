"""Add the packing buffers a share content is finalized with, and freeze them on
the rows finalized already.

What a finalized row's lists showed before is no longer knowable, so those rows
take the article's and the station's percentages as they are now: their lists
keep showing what they show today. The reverse needs no data step, as removing
the columns removes the frozen values. Uses the historical models so a fresh
database replays it schema-safe.
"""

from __future__ import annotations

from django.db import migrations, models
from django.db.models import IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce


def freeze_buffers_of_finalized_rows(apps, schema_editor):
    ShareContent = apps.get_model("commissioning", "ShareContent")
    ShareArticle = apps.get_model("commissioning", "ShareArticle")
    DeliveryStation = apps.get_model("commissioning", "DeliveryStation")

    def percentage(model, pk_field: str, field: str) -> Coalesce:
        return Coalesce(
            Subquery(model.objects.filter(pk=OuterRef(pk_field)).values(field)[:1]),
            0,
            output_field=IntegerField(),
        )

    ShareContent.objects.filter(is_finalized=True).update(
        percentage_added_to_commissioning_list_packing=percentage(
            ShareArticle,
            "share_article_id",
            "percentage_added_to_commissioning_list_packing",
        ),
        percentage_added_to_bulk_packing_list=(
            percentage(
                ShareArticle,
                "share_article_id",
                "percentage_added_to_bulk_packing_list",
            )
            + percentage(
                DeliveryStation,
                "delivery_station_id",
                "percentage_added_to_bulk_packing_list",
            )
        ),
    )


class Migration(migrations.Migration):

    dependencies = [
        ("commissioning", "0047_ordercontent_amount_per_pu"),
    ]

    operations = [
        migrations.AddField(
            model_name="sharecontent",
            name="percentage_added_to_bulk_packing_list",
            field=models.PositiveSmallIntegerField(
                blank=True, editable=False, null=True
            ),
        ),
        migrations.AddField(
            model_name="sharecontent",
            name="percentage_added_to_commissioning_list_packing",
            field=models.PositiveSmallIntegerField(
                blank=True, editable=False, null=True
            ),
        ),
        migrations.RunPython(
            freeze_buffers_of_finalized_rows, migrations.RunPython.noop
        ),
    ]
