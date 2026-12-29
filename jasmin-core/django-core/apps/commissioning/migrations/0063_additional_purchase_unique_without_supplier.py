from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("commissioning", "0062_invoice_early_payment_discount_until"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="additionaltheoreticalpurchase",
            constraint=models.UniqueConstraint(
                condition=models.Q(("seller__isnull", True)),
                fields=(
                    "year",
                    "delivery_week",
                    "day_number",
                    "share_article",
                    "unit",
                    "size",
                    "storage",
                ),
                name="addtheoreticalpurchase_unique_no_seller",
                nulls_distinct=False,
            ),
        ),
    ]
