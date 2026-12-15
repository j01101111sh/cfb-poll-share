"""Management command that reports how large the raw response archive is."""

import logging
from argparse import ArgumentParser
from typing import override

from django.core.management.base import BaseCommand
from django.db.models import Count

from stats.models import RawResponse
from stats.services import raw_archive

logger = logging.getLogger(__name__)

_MB = 1024 * 1024


class Command(BaseCommand):
    """Print the compressed and raw size of each archived season."""

    help = "Show the stored (gzip) and uncompressed size of the raw archive per season."

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the optional season filter."""
        parser.add_argument("--season", type=int, help="Only this season.")

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Write one line per season."""
        only = options.get("season")
        seasons = (
            RawResponse.objects.filter(ok=True)
            .exclude(season=None)
            .values("season")
            .annotate(responses=Count("pk"))
            .order_by("season")
        )
        for row in seasons:
            season = row["season"]
            if isinstance(only, int) and season != only:
                continue
            compressed, raw = raw_archive.season_size(season)
            self.stdout.write(
                f"{season}: {row['responses']} responses, "
                f"{compressed / _MB:.2f} MB stored, {raw / _MB:.2f} MB uncompressed"
            )
