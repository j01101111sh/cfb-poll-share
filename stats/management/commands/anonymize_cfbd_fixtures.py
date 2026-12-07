"""Management command that rewrites recorded CFBD fixtures into synthetic data."""

import logging
from argparse import ArgumentParser
from pathlib import Path
from typing import override

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from stats.services import cfbd_recording

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Replace real recorded CFBD responses with synthetic ones, in place."""

    help = (
        "Rewrite the recordings named in recorded_manifest.json into synthetic "
        "data with the same shape (invented names and ids, nudged numbers). "
        "record_cfbd_fixtures does this itself; use this for older recordings."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the folder option."""
        parser.add_argument(
            "--directory",
            type=Path,
            default=Path(settings.BASE_DIR) / "core" / "tests" / "fixtures" / "cfbd",
            help="Folder holding recorded_manifest.json (default: the fixtures).",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Rewrite the folder and list what changed."""
        directory = options["directory"]
        if not isinstance(directory, Path):
            raise CommandError("--directory must be a path")
        try:
            names = cfbd_recording.anonymize_directory(directory)
        except cfbd_recording.AlreadyAnonymizedError as error:
            raise CommandError(str(error)) from error
        except FileNotFoundError as error:
            raise CommandError(f"No manifest in {directory}") from error
        self.stdout.write(f"Anonymized {len(names)} files in {directory}.")
