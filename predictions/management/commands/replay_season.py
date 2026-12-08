"""Management command that replays a recorded season through lock and grade."""

import logging
from argparse import ArgumentParser
from pathlib import Path
from typing import override

from django.conf import settings
from django.core.management.base import CommandError
from django.db import transaction

from core.log.command_file import FileLoggedCommand
from predictions.services.replay import (
    ReplayError,
    ReplayIntegrityError,
    ReplayReport,
    run_replay,
)
from stats.models import Game, Season, SyncRun
from stats.services import seed_dev_data
from stats.services.snapshot_source import SnapshotError, SnapshotSource
from stats.services.sync_lock import SyncAlreadyRunningError

logger = logging.getLogger(__name__)


class _Discard(Exception):  # noqa: N818  # a control-flow signal, not an error
    """Raised to roll a replay back after it has been measured."""


def _sample_dir() -> Path:
    """Return the committed recordings folder."""
    return Path(settings.BASE_DIR) / "core" / "tests" / "fixtures" / "cfbd"


def _snapshot_season(directory: Path) -> int:
    """Return the season a snapshot folder names, or raise ``SnapshotError``."""
    named = SnapshotSource(directory).season
    if named is None:
        raise SnapshotError("The snapshot names no season; pass one")
    return named


def _replay_once(season: int, *, keep: bool) -> ReplayReport:
    """Replay ``season`` in a transaction, rolled back unless ``keep``."""
    report: ReplayReport | None = None
    try:
        with transaction.atomic():
            report = run_replay(season)
            if not keep:
                raise _Discard
    except _Discard:
        pass
    if report is None:  # pragma: no cover - run_replay either returned or raised
        raise ReplayError("The replay produced no report")
    return report


class Command(FileLoggedCommand):
    """Walk a recorded season week by week on a fake clock."""

    help = (
        "Replay a recorded season: lock picks before each kickoff on a fake "
        "clock, restore each result and grade it, then check that every graded "
        "pick locked before kickoff, no pick changed after locking, and a second "
        "run gives identical grades. Makes no CFBD calls. Dev and test settings "
        "only. Default data: the committed recording in core/tests/fixtures/cfbd."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the season, source and persistence options."""
        parser.add_argument(
            "season",
            nargs="?",
            type=int,
            help="Season year. Default: the snapshot's, or the newest loaded.",
        )
        parser.add_argument(
            "--from",
            dest="location",
            help="Snapshot folder to load when the database has no games.",
        )
        parser.add_argument(
            "--keep",
            action="store_true",
            help="Keep the replay's model, picks and grades after the final run. "
            "By default both runs are rolled back.",
        )
        parser.add_argument(
            "--single",
            action="store_true",
            help="Run once and skip the identical-second-run check.",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Load the season if needed, replay it, and report."""
        raw_season = options["season"]
        season = raw_season if isinstance(raw_season, int) else None
        keep = bool(options["keep"])
        location = str(options["location"]) if options["location"] is not None else None
        try:
            seed_dev_data.check_allowed(force=True)
            season = self._load(season, location)
            first = self._run(season, keep=keep and bool(options["single"]))
            if not options["single"]:
                second = self._run(season, keep=keep)
                if first.digest != second.digest:
                    raise CommandError(
                        "A second run gave different grades: "
                        f"{first.digest[:12]} != {second.digest[:12]}"
                    )
                self.stdout.write("Second run gave identical grades.")
        except (ReplayError, SnapshotError, seed_dev_data.SeedRefusedError) as error:
            raise CommandError(str(error)) from error
        except SyncAlreadyRunningError as error:
            raise CommandError(str(error)) from error
        except ReplayIntegrityError as error:
            for violation in error.violations:
                self.stderr.write(f"VIOLATION: {violation}")
            raise CommandError(str(error)) from error

    def _load(self, season: int | None, location: str | None) -> int:
        """Seed an empty database from the snapshot; return the season to replay."""
        if not Game.objects.exists():
            directory = Path(location) if location is not None else _sample_dir()
            chosen = season if season is not None else _snapshot_season(directory)
            report = seed_dev_data.seed(directory, season=chosen)
            if report.run.status != SyncRun.Status.SUCCEEDED:
                raise ReplayError(
                    f"Loading season {chosen} failed at "
                    f"{report.run.failed_resource}: {report.run.error}"
                )
            self.stdout.write(
                f"Loaded season {chosen}: {report.run.rows_upserted} rows, "
                "0 CFBD calls."
            )
            return chosen
        if season is not None:
            return season
        newest = Season.objects.filter(games__isnull=False).order_by("-year").first()
        if newest is None:
            raise ReplayError("No season has games; load one first.")
        return newest.year

    def _run(self, season: int, *, keep: bool) -> ReplayReport:
        """Replay once, print the summary and return it."""
        report = _replay_once(season, keep=keep)
        self.stdout.write(
            f"Replayed {report.season}: {report.games} final games over "
            f"{report.weeks} weeks, {report.sweeps} lock sweeps, "
            f"{report.picks} picks, {report.no_picks} no-picks, "
            f"{report.missed_locks} missed locks, {report.grade_results} grades. "
            f"Digest {report.digest[:12]}."
        )
        return report
