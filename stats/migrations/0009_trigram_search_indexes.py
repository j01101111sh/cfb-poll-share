import django.contrib.postgres.indexes
from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("stats", "0008_player_and_player_season"),
    ]

    operations = [
        # Idempotent: a no-op when pg_trgm is already installed.
        TrigramExtension(),
        migrations.AddIndex(
            model_name="player",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["name"], name="player_name_trgm", opclasses=["gin_trgm_ops"]
            ),
        ),
        migrations.AddIndex(
            model_name="team",
            index=django.contrib.postgres.indexes.GinIndex(
                fields=["school"], name="team_school_trgm", opclasses=["gin_trgm_ops"]
            ),
        ),
    ]
