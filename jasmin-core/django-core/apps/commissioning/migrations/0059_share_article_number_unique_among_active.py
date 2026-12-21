from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("commissioning", "0058_default_share_article_in_share_one_per_size"),
    ]

    operations = [
        migrations.AlterField(
            model_name="sharearticle",
            name="article_number",
            field=models.CharField(blank=True, max_length=50, null=True),
        ),
        migrations.AddConstraint(
            model_name="sharearticle",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_active", True)),
                fields=("article_number",),
                name="sharearticle_unique_active_article_number",
            ),
        ),
    ]
