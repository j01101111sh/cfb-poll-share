"""Management command that exports downloaded team logos as one snapshot asset."""

import logging
from argparse import ArgumentParser
from pathlib import Path
from typing import override

from django.core.management.base import CommandError

from core.log.command_file import FileLoggedCommand
from stats.services.snapshot_logos import export_logos
from stats.services.snapshot_source import SnapshotError

logger = logging.getLogger(__name__)


class Command(FileLoggedCommand):
    """Write the stored team logos in the layout ``seed_dev_data`` restores."""

    help = (
        "Export every downloaded team logo to a folder or cfbd-logos.tar.gz, the "
        "asset seed_dev_data --release restores. Makes no CFBD calls."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the output path."""
        parser.add_argument(
            "--output",
            type=Path,
            required=True,
            help="A folder, or a .tar.gz path such as snapshots/cfbd-logos.tar.gz.",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Export and report the logo count."""
        output = options["output"]
        if not isinstance(output, Path):
            raise CommandError("--output is required")
        try:
            count = export_logos(output)
        except SnapshotError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"Wrote {count} logos to {output}.")
