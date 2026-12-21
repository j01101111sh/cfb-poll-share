"""Management command that seeds the dev database from recorded CFBD responses."""

import logging
import tempfile
from argparse import ArgumentParser
from contextlib import ExitStack
from pathlib import Path
from typing import override

from django.conf import settings
from django.core.management.base import CommandError

from core.log.command_file import FileLoggedCommand
from core.log.redaction import register_secret
from core.services.dev_community.demo_season import NoDemoSeasonError
from core.services.dev_community.seed import seed_community
from core.services.progress_bar import ProgressReporter, reporter_for
from stats.models import Game, SyncRun
from stats.services import seed_dev_data
from stats.services.exporter_import.build import BuildResult, build_snapshots
from stats.services.exporter_import.errors import ExporterImportError
from stats.services.exporter_import.reader import open_sources, read_files
from stats.services.first_sync import seasons_to_sync
from stats.services.seed_game_efficiency import seed_game_efficiency
from stats.services.snapshot_fetch import (
    ReleaseAsset,
    find_logos_asset_url,
    list_release_assets,
    open_snapshot,
    read_token,
)
from stats.services.snapshot_logos import LOGOS_MANIFEST_NAME, restore_logos
from stats.services.snapshot_source import SnapshotError
from stats.services.sync_lock import SyncAlreadyRunningError
from stats.services.sync_registry import registry
from stats.services.team_logos import (
    download_deferred_logos,
    pause_logo_downloads,
)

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
        "loads snapshots; --release loads every cfbd-<season>.tar.gz of a release; "
        "--from-csv (repeatable) loads CSVs downloaded from the CFBD web exporter. "
        "--logos (or a release's cfbd-logos.tar.gz) restores team logos."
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
            "--from-csv",
            dest="csv_locations",
            action="append",
            help="Folder, .csv or .zip of CSVs downloaded from the CollegeFootballData "
            "web exporter (see docs/cfbd-exporter.md). Datasets are recognised by "
            "their header row. Repeat for several.",
        )
        parser.add_argument(
            "--release",
            help="GitHub release (owner/repo@tag): seed every cfbd-<season>.tar.gz "
            "asset, oldest season first.",
        )
        parser.add_argument(
            "--logos",
            help="Logos archive (folder, .zip, .tar.gz or https URL) made by "
            "export_cfbd_logos. With --release, cfbd-logos.tar.gz is used "
            "automatically when the release has it.",
        )
        parser.add_argument(
            "--token-env",
            help="Name of the environment variable holding a bearer token for "
            "--from URLs and --release (default for --release: DEV_SEED_TOKEN).",
        )
        parser.add_argument(
            "--all-seasons",
            action="store_true",
            help="With --release, seed every season in it instead of only the "
            "seasons CFBD_BACKFILL_SEASONS selects.",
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
            "--no-community",
            action="store_true",
            help="Skip the demo community content (members, rankings, models, "
            "forum) that is added after the warehouse seed.",
        )
        parser.add_argument(
            "--no-demo-games",
            action="store_true",
            help="With the community content, never add its synthetic schedule "
            "and box scores (a full season never gets them anyway).",
        )
        parser.add_argument(
            "--no-efficiency",
            action="store_true",
            help="Skip the synthetic per-game efficiency counts (plays, successful "
            "plays, total PPA) that are added last to games that have none.",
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
        raw_csv = options["csv_locations"]
        csv_locations = [str(x) for x in raw_csv] if isinstance(raw_csv, list) else []
        release = str(options["release"]) if options["release"] else ""
        all_seasons = bool(options["all_seasons"])
        logos = str(options["logos"]) if options["logos"] else ""
        token_env = str(options["token_env"]) if options["token_env"] else None
        season = options["season"] if isinstance(options["season"], int) else None
        if csv_locations and (release or locations):
            raise CommandError(
                "Use --from-csv on its own, not with --from or --release"
            )
        if release and locations:
            raise CommandError("Use --release or --from, not both")
        if season is not None and (len(locations) > 1 or release):
            raise CommandError("--season only works with a single --from")
        # A release named by the setting is a convenience, so a failure falls
        # back to the sample; one named on the command line is an error.
        configured = (
            not locations
            and not release
            and not csv_locations
            and bool(settings.DEV_SEED_RELEASE)
        )
        if configured:
            release = settings.DEV_SEED_RELEASE
        try:
            reports = self._seed(
                locations, release, token_env, season, csv_locations, all_seasons, logos
            )
        except ExporterImportError as error:
            raise CommandError(str(error)) from error
        except SnapshotError as error:
            if not configured:
                raise CommandError(str(error)) from error
            logger.warning(
                "Could not use DEV_SEED_RELEASE (%s); seeding the sample", error
            )
            self.stderr.write(f"Release unavailable ({error}); seeding the sample.")
            reports = self._seed([], "", None, None, [], False, "")
        except SyncAlreadyRunningError as error:
            raise CommandError(str(error)) from error
        self._report(reports)
        if not options["no_community"]:
            self._seed_community(demo_games=not options["no_demo_games"])
        if not options["no_efficiency"]:
            written = seed_game_efficiency()
            self.stdout.write(f"Efficiency seed: {written} synthetic rows written.")

    def _seed_community(self, *, demo_games: bool) -> None:
        """Add the demo community; a failure here never undoes the warehouse seed."""
        try:
            self.stdout.write(seed_community(demo_games=demo_games).summary())
        except NoDemoSeasonError as error:
            self.stderr.write(f"Community seed skipped: {error}")

    def _seed(
        self,
        locations: list[str],
        release: str,
        token_env: str | None,
        season: int | None,
        csv_locations: list[str],
        all_seasons: bool,
        logos: str = "",
    ) -> list[seed_dev_data.SeedReport]:
        """Open every source and replay them; temporary files go away on exit."""
        with ExitStack() as stack:
            directories: list[Path] = []
            logos_url = logos
            token: str | None = None
            if csv_locations:
                paths = stack.enter_context(open_sources(csv_locations))
                output = Path(stack.enter_context(tempfile.TemporaryDirectory()))
                built = build_snapshots(read_files(paths), season, output)
                self._report_import(built)
                directories.extend(built.directories)
            elif release:
                token = read_token(token_env)
                if token is None and settings.DEV_SEED_TOKEN:
                    token = str(settings.DEV_SEED_TOKEN)
                    register_secret(token)
                assets = list_release_assets(release, token=token)
                logos_url = logos or self._release_logos_url(release, token)
                if not all_seasons:
                    assets = self._limit_to_backfill(assets)
                for asset in assets:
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
            deferred: dict[int, str] = {}
            try:
                # With a logos archive, the replayed teams sync defers its CDN
                # downloads; only teams the archive lacks are fetched afterwards.
                if logos_url:
                    with pause_logo_downloads() as deferred:
                        reports = self._replay(directories, season, reporter)
                else:
                    reports = self._replay(directories, season, reporter)
            finally:
                reporter.finish()
            if logos_url:
                self._restore_logos(stack, logos_url, token_env, token)
                fetched = download_deferred_logos(deferred)
                if fetched:
                    self.stdout.write(
                        f"Downloaded {fetched} team logos missing from the archive."
                    )
            return reports

    def _replay(
        self, directories: list[Path], season: int | None, reporter: ProgressReporter
    ) -> list[seed_dev_data.SeedReport]:
        """Seed one snapshot, or several oldest season first."""
        per_season = len(registry.names())
        if len(directories) == 1:

            def observe(run: SyncRun) -> None:
                """Show resources finished for the one season."""
                reporter.update(
                    len(run.completed_resources), per_season, f"season {run.season}"
                )

            return [
                seed_dev_data.seed(directories[0], season=season, on_update=observe)
            ]
        return seed_dev_data.seed_all(directories, on_progress=reporter.update)

    def _release_logos_url(self, release: str, token: str | None) -> str:
        """Return the release's logos asset URL, or "" when it has none."""
        try:
            return find_logos_asset_url(release, token=token) or ""
        except SnapshotError as error:
            logger.warning("Could not look up the logos asset: %s", error)
            return ""

    def _restore_logos(
        self, stack: ExitStack, location: str, token_env: str | None, token: str | None
    ) -> None:
        """Copy the logos archive's images into MEDIA_ROOT and say how many."""
        # The data is already seeded, so a bad logos archive is only a warning.
        try:
            directory = stack.enter_context(
                open_snapshot(
                    location,
                    auth_env=token_env,
                    token=token,
                    marker=LOGOS_MANIFEST_NAME,
                )
            )
            self.stdout.write(f"Restored {restore_logos(directory)} team logos.")
        except SnapshotError as error:
            logger.warning("Could not restore logos: %s", error)
            self.stderr.write(f"Logos not restored ({error}).")

    def _limit_to_backfill(self, assets: list[ReleaseAsset]) -> list[ReleaseAsset]:
        """Keep only the seasons the first sync would load (CFBD_BACKFILL_SEASONS)."""
        wanted = set(seasons_to_sync())
        kept = [asset for asset in assets if asset.season in wanted]
        if not kept:
            have = ", ".join(str(asset.season) for asset in assets)
            raise SnapshotError(
                f"The release has no snapshot for season(s) {sorted(wanted)} "
                f"(CFBD_BACKFILL_SEASONS); it has {have}. Pass --all-seasons "
                "to seed them anyway."
            )
        skipped = len(assets) - len(kept)
        if skipped:
            self.stdout.write(
                f"Skipping {skipped} older season(s): CFBD_BACKFILL_SEASONS limits "
                "the seed (use --all-seasons to load them)."
            )
        return kept

    def _report_import(self, built: BuildResult) -> None:
        """Say what was read from the CSVs and what could not be used."""
        found = ", ".join(
            f"{count} x {name}" for name, count in built.files_per_dataset.items()
        )
        self.stdout.write(f"Read exporter CSVs: {found}.")
        for note in built.notes:
            self.stdout.write(note)
        for reason, count in built.tally.dropped.items():
            self.stdout.write(f"Skipped {count} {reason}.")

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
