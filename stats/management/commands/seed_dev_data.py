"""Management command that seeds the dev database from recorded CFBD responses."""

import logging
from argparse import ArgumentParser
from contextlib import ExitStack
from pathlib import Path
from typing import override

from django.conf import settings
from django.core.management.base import CommandError

from core.log.command_file import FileLoggedCommand
from core.log.redaction import register_secret
from core.services.progress_bar import reporter_for
from stats.models import Game, SyncRun
from stats.services import seed_dev_data
from stats.services.snapshot_fetch import (
    list_release_assets,
    open_snapshot,
    read_token,
)
from stats.services.snapshot_source import SnapshotError
from stats.services.sync_lock import SyncAlreadyRunningError
from stats.services.sync_registry import registry

logger = logging.getLogger(__name__)


def _sample_dir() -> Path:
    """Return the committed recordings folder."""
    return Path(settings.BASE_DIR) / "core" / "tests" / "fixtures" / "cfbd"


class Command(FileLoggedCommand):
    """Load recorded CFBD responses through the normal syncs."""

    help = (
        "Fill an empty dev database from recorded CFBD responses. Makes no "
        "CFBD calls. Default source: the recordings in core/tests/fixtures/cfbd "
        "(or the DEV_SEED_RELEASE release when configured). --from (repeatable) "
        "loads snapshots; --release loads every cfbd-<season>.tar.gz of a release."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the source, season and safety flags."""
        parser.add_argument(
            "--from",
            dest="location",
            action="append",
            help="Snapshot folder, .zip, .tar.gz or https URL. Repeat for several; "
            "they replay oldest season first.",
        )
        parser.add_argument(
            "--release",
            help="GitHub release (owner/repo@tag): seed every cfbd-<season>.tar.gz "
            "asset, oldest season first.",
        )
        parser.add_argument(
            "--token-env",
            help="Name of the environment variable holding a bearer token for "
            "--from URLs and --release (default for --release: DEV_SEED_TOKEN).",
        )
        parser.add_argument(
            "--season",
            type=int,
            help="Default: the snapshot's season. Only valid with one source.",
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
        """Check the guards, gather the sources, run the seed and report."""
        force = bool(options["force"])
        try:
            seed_dev_data.check_allowed(force=force or bool(options["if_empty"]))
        except seed_dev_data.SeedRefusedError as error:
            raise CommandError(str(error)) from error
        if options["if_empty"] and not force and Game.objects.exists():
            self.stdout.write("Database already has games; nothing to seed.")
            return
        raw_locations = options["location"]
        locations = (
            [str(x) for x in raw_locations] if isinstance(raw_locations, list) else []
        )
        release = str(options["release"]) if options["release"] else ""
        token_env = str(options["token_env"]) if options["token_env"] else None
        season = options["season"] if isinstance(options["season"], int) else None
        if release and locations:
            raise CommandError("Use --release or --from, not both")
        if season is not None and (len(locations) > 1 or release):
            raise CommandError("--season only works with a single --from")
        # A release named by the setting is a convenience, so a failure falls
        # back to the sample; one named on the command line is an error.
        configured = not locations and not release and bool(settings.DEV_SEED_RELEASE)
        if configured:
            release = settings.DEV_SEED_RELEASE
        try:
            reports = self._seed(locations, release, token_env, season)
        except SnapshotError as error:
            if not configured:
                raise CommandError(str(error)) from error
            logger.warning(
                "Could not use DEV_SEED_RELEASE (%s); seeding the sample", error
            )
            self.stderr.write(f"Release unavailable ({error}); seeding the sample.")
            reports = self._seed([], "", None, None)
        except SyncAlreadyRunningError as error:
            raise CommandError(str(error)) from error
        self._report(reports)

    def _seed(
        self,
        locations: list[str],
        release: str,
        token_env: str | None,
        season: int | None,
    ) -> list[seed_dev_data.SeedReport]:
        """Open every source and replay them; temporary files go away on exit."""
        with ExitStack() as stack:
            directories: list[Path] = []
            if release:
                token = read_token(token_env)
                if token is None and settings.DEV_SEED_TOKEN:
                    token = settings.DEV_SEED_TOKEN
                    register_secret(token)
                for asset in list_release_assets(release, token=token):
                    self.stdout.write(f"Fetching {asset.name}")
                    directories.append(
                        stack.enter_context(open_snapshot(asset.url, token=token))
                    )
            else:
                for location in locations or [str(_sample_dir())]:
                    directories.append(
                        stack.enter_context(open_snapshot(location, auth_env=token_env))
                    )
            reporter = reporter_for(self.stdout)
            try:
                if len(directories) == 1:
                    per_season = len(registry.names())

                    def observe(run: SyncRun) -> None:
                        """Show resources finished for the one season."""
                        reporter.update(
                            len(run.completed_resources),
                            per_season,
                            f"season {run.season}",
                        )

                    return [
                        seed_dev_data.seed(
                            directories[0], season=season, on_update=observe
                        )
                    ]
                return seed_dev_data.seed_all(directories, on_progress=reporter.update)
            finally:
                reporter.finish()

    def _report(self, reports: list[seed_dev_data.SeedReport]) -> None:
        """Print one line per run and fail if a run failed."""
        for report in reports:
            run = report.run
            self.stdout.write(
                f"Seed run {run.pk} (season {run.season}) {run.status}: "
                f"{run.rows_upserted} rows, {report.requests_served} recorded "
                "requests, 0 CFBD calls."
            )
            if report.misses:
                self.stdout.write(
                    f"{len(report.misses)} requests were not in the snapshot (skipped)."
                )
            if run.status != SyncRun.Status.SUCCEEDED:
                raise CommandError(f"Seed failed at {run.failed_resource}: {run.error}")
