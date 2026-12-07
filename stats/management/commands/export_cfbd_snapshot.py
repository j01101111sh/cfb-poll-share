"""Management command that exports the raw response archive as a snapshot."""

import logging
from argparse import ArgumentParser
from pathlib import Path
from typing import override

from django.core.management.base import CommandError

from core.log.command_file import FileLoggedCommand
from core.services.progress_bar import reporter_for
from stats.services.snapshot_export import export_snapshots
from stats.services.snapshot_source import SnapshotError

logger = logging.getLogger(__name__)


class Command(FileLoggedCommand):
    """Write archived CFBD responses in the layout ``seed_dev_data --from`` reads."""

    help = (
        "Export the newest archived CFBD response per request for --season to a "
        "folder or .tar.gz. Makes no CFBD calls."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the season and output path."""
        parser.add_argument(
            "--season",
            type=int,
            action="append",
            required=True,
            help="Season to export; repeat for several (then --output is a folder).",
        )
        parser.add_argument(
            "--output",
            type=Path,
            required=True,
            help="One season: a folder or .tar.gz path. Several: a folder that "
            "receives cfbd-<season>.tar.gz for each.",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Export and report the file count."""
        seasons, output = options["season"], options["output"]
        if not isinstance(seasons, list) or not isinstance(output, Path):
            raise CommandError("--season and --output are required")
        reporter = reporter_for(self.stdout)
        try:
            written = export_snapshots(
                [int(s) for s in seasons], output, on_progress=reporter.update
            )
        except SnapshotError as error:
            raise CommandError(str(error)) from error
        finally:
            reporter.finish()
        for path in written:
            self.stdout.write(f"Wrote {path}.")
