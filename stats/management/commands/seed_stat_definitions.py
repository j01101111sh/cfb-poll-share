"""Management command that seeds the stat definitions by hand."""

from typing import override

from django.core.management.base import BaseCommand

from stats.services.seed_stat_definitions import seed_stat_definitions


class Command(BaseCommand):
    """Upsert ``StatDefinition`` rows from ``stats/data/stat_definitions.json``."""

    help = (
        "Create or update stat definitions from the versioned file. Never "
        "deletes. Also runs at container start."
    )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Run the seed and print what it did."""
        result = seed_stat_definitions()
        self.stdout.write(
            f"Stat definitions: {result.created} created, "
            f"{result.updated} updated, {result.unchanged} unchanged."
        )
