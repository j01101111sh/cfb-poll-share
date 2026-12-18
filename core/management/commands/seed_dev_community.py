"""Management command that seeds demo users, rankings, models and forum posts."""

import logging
from argparse import ArgumentParser
from typing import override

from django.core.management.base import CommandError

from core.log.command_file import FileLoggedCommand
from core.services.dev_community.demo_season import NoDemoSeasonError
from core.services.dev_community.seed import seed_community
from stats.services.seed_dev_data import SeedRefusedError

logger = logging.getLogger(__name__)


class Command(FileLoggedCommand):
    """Add demo community content on top of the warehouse data."""

    help = (
        "Create demo members, rankings, predictive models, a playoff bracket, "
        "forum threads and model comments (docs/dev-seed.md). Needs warehouse "
        "data (run seed_dev_data first). Makes no CFBD calls, is safe to run "
        "again, and refuses outside the dev and test settings."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the demo-games opt-out."""
        parser.add_argument(
            "--no-demo-games",
            action="store_true",
            help="Never add the synthetic schedule and box scores; build only on "
            "the games already in the database. A season with 40 or more finished "
            "games never gets them anyway.",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Run the seed and print the totals."""
        try:
            report = seed_community(demo_games=not options["no_demo_games"])
        except SeedRefusedError as error:
            raise CommandError(str(error)) from error
        except NoDemoSeasonError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(report.summary())
