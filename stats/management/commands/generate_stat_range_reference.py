"""Management command that writes, or checks, the stat range table in the docs."""

import logging
from argparse import ArgumentParser
from pathlib import Path
from typing import override

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from stats.services.stat_range_reference import replace_table

logger = logging.getLogger(__name__)

DOCUMENT_PATH = Path(settings.BASE_DIR) / "docs" / "data-quality.md"


class Command(BaseCommand):
    """Generate the per-stat range table in docs/data-quality.md."""

    help = "Write the stat range table. With --check, fail if it is out of date."

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add ``--check``."""
        parser.add_argument(
            "--check",
            action="store_true",
            help="Write nothing; exit with an error if the table is out of date.",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Write the table, or compare it with the file on disk."""
        current = DOCUMENT_PATH.read_text(encoding="utf-8")
        try:
            text = replace_table(current)
        except ValueError as error:
            raise CommandError(f"docs/data-quality.md: {error}") from error
        if options["check"]:
            if current != text:
                raise CommandError(
                    "The stat range table in docs/data-quality.md is out of date. "
                    "Run `uv run python manage.py generate_stat_range_reference` "
                    "and commit the result."
                )
            self.stdout.write("The stat range table is up to date.")
            return
        if current == text:
            self.stdout.write("The stat range table is already up to date.")
            return
        DOCUMENT_PATH.write_text(text, encoding="utf-8")
        logger.info("Wrote %s", DOCUMENT_PATH)
        self.stdout.write(f"Wrote {DOCUMENT_PATH}.")
