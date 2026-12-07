"""Management command that exports the raw response archive as a snapshot."""

import logging
from argparse import ArgumentParser
from pathlib import Path
from typing import override

from django.core.management.base import BaseCommand, CommandError

from stats.services.snapshot_export import export_snapshot
from stats.services.snapshot_source import SnapshotError

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Write archived CFBD responses in the layout ``seed_dev_data --from`` reads."""

    help = (
        "Export the newest archived CFBD response per request for --season to a "
        "folder or .tar.gz. Makes no CFBD calls."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the season and output path."""
        parser.add_argument("--season", type=int, required=True)
        parser.add_argument(
            "--output", type=Path, required=True, help="A folder, or a .tar.gz path."
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Export and report the file count."""
        season, output = options["season"], options["output"]
        if not isinstance(season, int) or not isinstance(output, Path):
            raise CommandError("--season and --output are required")
        try:
            count = export_snapshot(season, output)
        except SnapshotError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"Wrote {count} responses to {output}.")
