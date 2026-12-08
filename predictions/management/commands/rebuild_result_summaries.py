"""Management command that rebuilds the season and weekly result summaries."""

import logging
from argparse import ArgumentParser
from typing import Any, override

from django.core.management.base import BaseCommand

from predictions.services import result_summaries

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Rebuild summaries from ``GradeResult``. Never calls CFBD."""

    help = (
        "Rebuild ModelSeasonSummary and ModelWeekSummary from GradeResult. "
        "Optionally limit to one season or model."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the optional season and model filters."""
        parser.add_argument("--season", type=int, help="Rebuild only this season.")
        parser.add_argument(
            "--model", type=int, action="append", help="Rebuild only this model id."
        )

    @override
    def handle(self, *args: Any, **options: Any) -> None:
        """Rebuild and report how many week rows were written."""
        count = result_summaries.rebuild(
            model_ids=options["model"], season=options["season"]
        )
        self.stdout.write(f"Rebuilt {count} weekly summaries.")
