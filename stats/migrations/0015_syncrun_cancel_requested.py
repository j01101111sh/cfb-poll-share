from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("stats", "0014_data_quality_findings"),
        ("stats", "0014_sync_run_status_kind"),
    ]

    operations = [
        migrations.AddField(
            model_name="syncrun",
            name="cancel_requested",
            field=models.BooleanField(default=False),
        ),
    ]
