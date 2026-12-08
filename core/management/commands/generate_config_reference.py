"""Management command that writes, or checks, ``docs/configuration.md``."""

import logging
from argparse import ArgumentParser
from pathlib import Path
from typing import override

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.services.config_reference import render_config_reference

logger = logging.getLogger(__name__)

REFERENCE_PATH = Path(settings.BASE_DIR) / "docs" / "configuration.md"


class Command(BaseCommand):
    """Generate the configuration reference from the settings registry."""

    help = "Write docs/configuration.md. With --check, fail if it is out of date."

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add ``--check``."""
        parser.add_argument(
            "--check",
            action="store_true",
            help="Write nothing; exit with an error if the file is out of date.",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Write the reference, or compare it with the file on disk."""
        text = render_config_reference()
        current = (
            REFERENCE_PATH.read_text(encoding="utf-8")
            if REFERENCE_PATH.exists()
            else None
        )
        if options["check"]:
            if current != text:
                raise CommandError(
                    "docs/configuration.md is out of date. Run "
                    "`uv run python manage.py generate_config_reference` "
                    "and commit the result."
                )
            self.stdout.write("docs/configuration.md is up to date.")
            return
        if current == text:
            self.stdout.write("docs/configuration.md is already up to date.")
            return
        REFERENCE_PATH.write_text(text, encoding="utf-8")
        logger.info("Wrote %s", REFERENCE_PATH)
        self.stdout.write(f"Wrote {REFERENCE_PATH}.")
