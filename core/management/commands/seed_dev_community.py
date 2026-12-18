"""Management command that seeds demo users, rankings, models and forum posts."""

import logging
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
    def handle(self, *args: object, **options: object) -> None:
        """Run the seed and print the totals."""
        try:
            report = seed_community()
        except SeedRefusedError as error:
            raise CommandError(str(error)) from error
        except NoDemoSeasonError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(report.summary())
