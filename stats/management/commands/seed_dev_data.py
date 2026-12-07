"""Management command that seeds the dev database from recorded CFBD responses."""

import logging
from argparse import ArgumentParser
from pathlib import Path
from typing import override

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from stats.models import Game, SyncRun
from stats.services import seed_dev_data
from stats.services.snapshot_fetch import open_snapshot
from stats.services.snapshot_source import SnapshotError
from stats.services.sync_lock import SyncAlreadyRunningError

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Load recorded CFBD responses through the normal syncs."""

    help = (
        "Fill an empty dev database from recorded CFBD responses. Makes no "
        "CFBD calls. Default source: the recordings in core/tests/fixtures/cfbd. "
        "--from loads a full snapshot (folder, .zip, .tar.gz or https URL)."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the source, season and safety flags."""
        parser.add_argument(
            "--from",
            dest="location",
            help="Snapshot folder, .zip, .tar.gz or https URL (default: the recordings).",
        )
        parser.add_argument(
            "--token-env",
            help="Name of the environment variable holding a bearer token for the URL.",
        )
        parser.add_argument(
            "--season", type=int, help="Default: the snapshot's season."
        )
        parser.add_argument(
            "--force", action="store_true", help="Seed even if games already exist."
        )
        parser.add_argument(
            "--if-empty",
            action="store_true",
            help="Do nothing, successfully, if games already exist (for automation).",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Check the guards, run the seed and report."""
        force = bool(options["force"])
        try:
            seed_dev_data.check_allowed(force=force or bool(options["if_empty"]))
        except seed_dev_data.SeedRefusedError as error:
            raise CommandError(str(error)) from error
        if options["if_empty"] and not force and Game.objects.exists():
            self.stdout.write("Database already has games; nothing to seed.")
            return
        location = options["location"]
        if location is None:
            location = str(
                Path(settings.BASE_DIR) / "core" / "tests" / "fixtures" / "cfbd"
            )
        season = options["season"]
        token_env = options["token_env"]
        try:
            with open_snapshot(
                str(location), token_env=str(token_env) if token_env else None
            ) as directory:
                report = seed_dev_data.seed(
                    directory, season=season if isinstance(season, int) else None
                )
        except (SnapshotError, SyncAlreadyRunningError) as error:
            raise CommandError(str(error)) from error
        run = report.run
        self.stdout.write(
            f"Seed run {run.pk} {run.status}: {run.rows_upserted} rows, "
            f"{report.requests_served} recorded requests, 0 CFBD calls."
        )
        if report.misses:
            self.stdout.write(
                f"{len(report.misses)} requests were not in the snapshot (skipped)."
            )
        if run.status != SyncRun.Status.SUCCEEDED:
            raise CommandError(f"Seed failed at {run.failed_resource}: {run.error}")
