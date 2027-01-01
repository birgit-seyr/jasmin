"""Adds the storage to the uniqueness of the additional planned harvests and of
the additional planned purchases per supplier.

The new keys only widen what is allowed, so every existing row satisfies them.
Each new constraint is added before the old one goes, so the tables are never
without one. The reverse restores the narrower keys; it fails, and changes
nothing, once two rows differ only by their storage.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("commissioning", "0068_retire_unread_columns"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="additionaltheoreticalharvest",
            constraint=models.UniqueConstraint(
                condition=models.Q(("day_number__isnull", False)),
                fields=(
                    "year",
                    "delivery_week",
                    "day_number",
                    "share_article",
                    "unit",
                    "size",
                    "storage",
                    "for_share_content",
                    "for_order_content",
                ),
                name="addtheoreticalharvest_unique_per_storage",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="additionaltheoreticalharvest",
            name="addtheoreticalharvest_unique_full",
        ),
        migrations.AddConstraint(
            model_name="additionaltheoreticalpurchase",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("day_number__isnull", False), ("seller__isnull", False)
                ),
                fields=(
                    "year",
                    "delivery_week",
                    "day_number",
                    "share_article",
                    "unit",
                    "size",
                    "seller",
                    "storage",
                ),
                name="addtheoreticalpurchase_unique_per_seller_and_storage",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="additionaltheoreticalpurchase",
            name="addtheoreticalpurchase_unique_full",
        ),
    ]
