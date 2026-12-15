"""Fill a development database from recorded CFBD responses, with zero API calls.

The seed runs the normal resource syncs (teams, games, stats, polls, lines)
through ``run_sync`` with a ``SnapshotSource`` in place of the CFBD client, so
the data goes through exactly the parsers and upserts a real sync uses.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from stats.models import Game, SyncRun
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.snapshot_logos import restore_logos
from stats.services.snapshot_source import SnapshotError, SnapshotSource
from stats.services.sync_orchestrator import RunObserver, run_sync
from stats.services.sync_registry import registry

logger = logging.getLogger(__name__)

# Settings modules where seeding fake-or-recorded data is acceptable.
ALLOWED_SETTINGS = frozenset({"config.settings.dev", "config.settings.test"})


class SeedRefusedError(Exception):
    """Seeding is not allowed here (production settings or a populated database)."""


@dataclass(frozen=True, slots=True)
class SeedReport:
    """What a seed run did."""

    run: SyncRun
    requests_served: int
    # Requests the snapshot did not hold; those resources got no rows.
    misses: tuple[str, ...]


def check_allowed(*, force: bool) -> None:
    """Raise ``SeedRefusedError`` unless seeding is safe here.

    Seeding is refused outside the dev and test settings, and on a database
    that already has games unless ``force`` is set.
    """
    if settings.SETTINGS_MODULE not in ALLOWED_SETTINGS:
        raise SeedRefusedError(
            f"Refusing to seed under {settings.SETTINGS_MODULE}: "
            "only the dev and test settings are allowed."
        )
    if not force and Game.objects.exists():
        raise SeedRefusedError(
            "The database already has games. Use --force to seed anyway."
        )


def seed(
    directory: Path,
    *,
    season: int | None = None,
    on_update: RunObserver | None = None,
) -> SeedReport:
    """Replay the snapshot in ``directory`` into the database.

    Args:
        directory: A folder holding ``recorded_manifest.json``.
        season: The season to load; defaults to the manifest's season.
        on_update: Called with the run as it starts and after each resource.

    Raises:
        SnapshotError: If the snapshot is unreadable, or names no season and
            none was given.
        SyncAlreadyRunningError: If a real sync is running.
    """
    source = SnapshotSource(directory)
    chosen = season if season is not None else source.season
    if chosen is None:
        raise SnapshotError("The snapshot names no season; pass --season")
    seed_stat_definitions()
    run = run_sync(
        SyncRun.Kind.REDERIVE,
        chosen,
        client_factory=lambda _: source,
        on_update=on_update,
    )
    restored = restore_logos(directory)
    logger.info(
        "Seed run %s %s: %d requests unanswered, %d logos restored",
        run.pk,
        run.status,
        len(source.misses),
        restored,
    )
    return SeedReport(run, len(source), tuple(source.misses))


def seed_all(
    directories: Sequence[Path],
    on_progress: Callable[[int, int, str], None] | None = None,
) -> list[SeedReport]:
    """Replay several snapshots, oldest season first, stopping after a failed run.

    Oldest first means the newest season's team data (names, colours, logos) is
    written last and wins. Each snapshot names its own season.
    ``on_progress(done, total, label)`` counts resources over all snapshots.

    Raises:
        SnapshotError: If a snapshot is unreadable or names no season.
    """
    ordered = sorted(directories, key=lambda d: SnapshotSource(d).season or 0)
    reports: list[SeedReport] = []
    per_season = len(registry.names())
    total = per_season * len(ordered)
    for index, directory in enumerate(ordered):

        def observe(run: SyncRun, index: int = index) -> None:
            """Report resources finished so far over every snapshot."""
            if on_progress is not None:
                done = index * per_season + len(run.completed_resources)
                on_progress(done, total, f"season {run.season}")

        report = seed(directory, on_update=observe)
        reports.append(report)
        if report.run.status != SyncRun.Status.SUCCEEDED:
            break
    return reports
