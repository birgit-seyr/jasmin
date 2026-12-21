from django.db import migrations, models


def keep_one_amount_per_size(apps, schema_editor):
    """Keep one amount per article and share size, in the article's own unit.
    A row without a unit takes the article's; a row in another unit is
    deleted, since the forecast and the planning would read its quantity as
    one of the article's unit."""
    default_amounts = apps.get_model("commissioning", "DefaultShareArticleInShare")
    kept_pairs = set()
    to_delete = []
    to_fill = []
    rows = default_amounts.objects.select_related("share_article").order_by("pk")
    for row in rows.iterator():
        article_unit = row.share_article.default_movement_unit
        pair = (row.share_article_id, row.share_type_variation_id)
        if row.unit not in (None, "", article_unit) or pair in kept_pairs:
            to_delete.append(row.pk)
            continue
        kept_pairs.add(pair)
        if row.unit != article_unit:
            to_fill.append((row.pk, article_unit))
    default_amounts.objects.filter(pk__in=to_delete).delete()
    for pk, unit in to_fill:
        default_amounts.objects.filter(pk=pk).update(unit=unit)


class Migration(migrations.Migration):

    dependencies = [
        ("commissioning", "0057_offer_pdf"),
    ]

    operations = [
        migrations.RunPython(keep_one_amount_per_size, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="defaultsharearticleinshare",
            name="default_share_article_in_share_unique_pair",
        ),
        migrations.AddConstraint(
            model_name="defaultsharearticleinshare",
            constraint=models.UniqueConstraint(
                fields=("share_article", "share_type_variation"),
                name="default_share_article_in_share_one_per_size",
            ),
        ),
    ]
