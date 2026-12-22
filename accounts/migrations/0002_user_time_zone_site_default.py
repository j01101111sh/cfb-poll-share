"""Let a member's time zone be empty, meaning the site's time zone."""

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

import accounts.models.user


def follow_site_zone(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Empty every stored ``UTC``, which was the old default for every account."""
    users = apps.get_model("accounts", "User")
    users.objects.filter(time_zone="UTC").update(time_zone="")


def restore_utc(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Give empty rows the old ``UTC`` default again."""
    users = apps.get_model("accounts", "User")
    users.objects.filter(time_zone="").update(time_zone="UTC")


class Migration(migrations.Migration):
    """Make ``User.time_zone`` optional and move old defaults to empty."""

    dependencies = [("accounts", "0001_initial")]

    operations = [
        migrations.AlterField(
            model_name="user",
            name="time_zone",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Times on the site are shown in this zone. Leave empty "
                "to follow the site's time zone.",
                max_length=64,
                validators=[accounts.models.user.validate_time_zone],
            ),
        ),
        migrations.RunPython(follow_site_zone, restore_utc),
    ]
