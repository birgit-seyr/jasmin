from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('commissioning', '0064_clear_notes_of_deleted_order_lines'),
    ]

    operations = [
        migrations.AddField(
            model_name='subscription',
            name='renewal_declined_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
