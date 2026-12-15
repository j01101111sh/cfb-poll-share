"""The in-season schedule: when to sync, and what each sync covers.

Two recurring tasks use this module. The weekly task runs once a week after the
games are done: it syncs the week that just finished, re-syncs the week before
it to pick up corrections, and loads lines for the week ahead. The game-day
status task is a light games-only sync that runs at an interval while games are
being played. Neither one makes a call out of season, because both read the
stored games to decide: no game near ``now`` means nothing to do. Neither asks
CFBD to find that out.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db.models import Max, Min

from core.services import runtime_settings
from stats.models import Game, SeasonType, SyncRun
from stats.services.season import current_season
from stats.services.sync_game_advanced import GAME_ADVANCED
from stats.services.sync_game_stats import GAME_STATS
from stats.services.sync_lock import SyncAlreadyRunningError
from stats.services.sync_orchestrator import run_sync
from stats.services.sync_player_season_stats import PLAYER_SEASON_STATS
from stats.services.sync_registry import (
    GAMES,
    LINES,
    POLLS,
    RATINGS,
    SyncRegistry,
    registry,
)
from stats.services.sync_team_season_stats import TEAM_SEASON_STATS

logger = logging.getLogger(__name__)

# The weekly sync starts this long before the first kickoff of the season, so
# week 0 lines are in place, and stops this long after the last game.
SEASON_LEAD = timedelta(days=7)
SEASON_TAIL = timedelta(days=3)

# A game counts as being played from an hour before kickoff to this long after.
STATUS_LEAD = timedelta(hours=1)
STATUS_WINDOW = timedelta(hours=6)

# Ticks of the status task are a few seconds off the interval; this slack keeps
# a 30-minute interval from being stretched to 35 by that.
TICK_SLACK = timedelta(minutes=1)

# A failing weekly step is retried every hour, but only this many times per
# weekly slot, so a CFBD outage cannot spend the quota on retries.
MAX_FAILED_ATTEMPTS = 3

# What the weekly sync syncs for the week that just finished, for the week
# before it (corrections), and for the week ahead.
FINISHED_WEEK_RESOURCES = (
    GAMES,
    POLLS,
    RATINGS,
    TEAM_SEASON_STATS,
    PLAYER_SEASON_STATS,
    GAME_STATS,
    GAME_ADVANCED,
)
PRIOR_WEEK_RESOURCES = (GAMES, GAME_STATS)
UPCOMING_WEEK_RESOURCES = (LINES,)
# Once the regular season is over, one season-wide run covers everything,
# because CFBD's week filter only reaches the regular season.
POSTSEASON_RESOURCES = (
    GAMES,
    POLLS,
    LINES,
    RATINGS,
    TEAM_SEASON_STATS,
    PLAYER_SEASON_STATS,
    GAME_STATS,
    GAME_ADVANCED,
)


@dataclass(frozen=True, slots=True)
class SyncStep:
    """One orchestrator run of the weekly sync."""

    season: int
    # None means the whole season.
    week: int | None
    resources: tuple[str, ...]


def _registered(
    names: Sequence[str], sync_registry: SyncRegistry = registry
) -> tuple[str, ...]:
    """Return the names of ``names`` that are registered, in the given order."""
    return tuple(name for name in names if sync_registry.has(name))


def in_season(now: datetime, season: int) -> bool:
    """Return whether ``now`` is inside the season's stored game dates.

    The window runs from a week before the first kickoff to a few days after
    the last. A season with no stored games is never in season.
    """
    bounds = Game.objects.filter(season_id=season, start_date__isnull=False).aggregate(
        first=Min("start_date"), last=Max("start_date")
    )
    first = bounds["first"]
    last = bounds["last"]
    if not isinstance(first, datetime) or not isinstance(last, datetime):
        return False
    return first - SEASON_LEAD <= now <= last + SEASON_TAIL


def weekly_slot(now: datetime) -> datetime:
    """Return the latest weekly start time at or before ``now``.

    The slot is the configured weekday and hour, UTC.
    """
    weekday = runtime_settings.get_int("SYNC_WEEKLY_WEEKDAY")
    hour = runtime_settings.get_int("SYNC_WEEKLY_HOUR_UTC")
    slot = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    slot -= timedelta(days=(slot.weekday() - weekday) % 7)
    if slot > now:
        slot -= timedelta(days=7)
    return slot


def weekly_steps(season: int, sync_registry: SyncRegistry = registry) -> list[SyncStep]:
    """Return the runs of the weekly sync, from the games stored so far.

    While regular-season games are unfinished: the latest finished week, the
    week before it and the next week's lines. Once every regular-season game
    is finished: a single season-wide run for the postseason.
    """
    games = Game.objects.filter(season_id=season, cancelled=False)
    regular = games.filter(season_type=SeasonType.REGULAR)
    unfinished = regular.filter(completed=False, missing_from_feed=False)
    if regular.exists() and not unfinished.exists():
        resources = _registered(POSTSEASON_RESOURCES, sync_registry)
        return [SyncStep(season, None, resources)] if resources else []

    weeks = set(regular.values_list("week", flat=True))
    finished = regular.filter(completed=True).aggregate(week=Max("week"))["week"]
    steps: list[SyncStep] = []
    if finished is not None:
        steps.append(
            SyncStep(
                season, finished, _registered(FINISHED_WEEK_RESOURCES, sync_registry)
            )
        )
        if finished - 1 in weeks:
            steps.append(
                SyncStep(
                    season,
                    finished - 1,
                    _registered(PRIOR_WEEK_RESOURCES, sync_registry),
                )
            )
    upcoming = [week for week in weeks if finished is None or week > finished]
    if upcoming:
        steps.append(
            SyncStep(
                season,
                min(upcoming),
                _registered(UPCOMING_WEEK_RESOURCES, sync_registry),
            )
        )
    return [step for step in steps if step.resources]


def _step_done(step: SyncStep, since: datetime) -> bool:
    """Return whether a run since ``since`` already finished every resource of ``step``."""
    runs = SyncRun.objects.filter(
        kind=SyncRun.Kind.INCREMENTAL,
        season=step.season,
        week=step.week,
        status=SyncRun.Status.SUCCEEDED,
        started_at__gte=since,
    )
    return any(set(step.resources) <= set(run.completed_resources) for run in runs)


def run_weekly_sync(now: datetime) -> list[SyncRun]:
    """Run the weekly sync if it is due and return the runs made.

    Due means: syncs are on, the current season is in season, and the steps of
    the latest weekly slot are not all done yet. A step that failed is retried
    on later calls, at most ``MAX_FAILED_ATTEMPTS`` times per slot. The first
    failure stops the rest, since the next call resumes it.
    """
    if not runtime_settings.get_bool("SYNC_ENABLED"):
        return []
    if not runtime_settings.get_str("CFBD_API_KEY"):
        return []
    season = current_season(now.date())
    if not in_season(now, season):
        logger.debug("Weekly sync skipped: %d is not in season", season)
        return []
    slot = weekly_slot(now)
    failures = SyncRun.objects.filter(
        kind=SyncRun.Kind.INCREMENTAL,
        season=season,
        status=SyncRun.Status.FAILED,
        started_at__gte=slot,
    ).count()
    if failures >= MAX_FAILED_ATTEMPTS:
        logger.warning(
            "Weekly sync gave up for this week after %d failed attempts", failures
        )
        return []
    runs: list[SyncRun] = []
    for step in weekly_steps(season):
        if _step_done(step, slot):
            continue
        try:
            run = run_sync(
                SyncRun.Kind.INCREMENTAL,
                step.season,
                step.week,
                resources=step.resources,
                scheduled=True,
            )
        except SyncAlreadyRunningError:
            logger.info("Weekly sync deferred: another sync is running")
            break
        runs.append(run)
        if run.status != SyncRun.Status.SUCCEEDED:
            break
    return runs


def status_scopes(now: datetime) -> list[tuple[int, int | None]]:
    """Return the ``(season, week)`` scopes that need a status sync at ``now``.

    A game is being played from an hour before kickoff to six hours after, until
    a sync sees it finished. The postseason is synced season-wide (week None),
    because CFBD's week filter only reaches the regular season.
    """
    season = current_season(now.date())
    playing = Game.objects.filter(
        season_id=season,
        completed=False,
        cancelled=False,
        missing_from_feed=False,
        start_date__gte=now - STATUS_WINDOW,
        start_date__lte=now + STATUS_LEAD,
    )
    rows = playing.values_list("season_type", "week").distinct()
    scopes: set[tuple[int, int | None]] = set()
    for season_type, week in rows:
        scopes.add((season, week if season_type == SeasonType.REGULAR else None))
    return sorted(scopes, key=lambda scope: (scope[1] is None, scope[1] or 0))


def status_due(now: datetime) -> bool:
    """Return whether the status interval has passed since the last status run."""
    interval = timedelta(
        minutes=runtime_settings.get_int("SYNC_STATUS_INTERVAL_MINUTES")
    )
    last = (
        SyncRun.objects.filter(kind=SyncRun.Kind.STATUS)
        .order_by("-started_at")
        .values_list("started_at", flat=True)
        .first()
    )
    return last is None or now - last >= interval - TICK_SLACK


def run_status_sync(now: datetime) -> list[SyncRun]:
    """Run a games-only sync if games are being played and the interval is up.

    The interval counts from the start of the last status run, failed or not,
    so a failing CFBD is not called more often than usual.
    """
    if not runtime_settings.get_bool("SYNC_ENABLED"):
        return []
    if not runtime_settings.get_str("CFBD_API_KEY"):
        return []
    scopes = status_scopes(now)
    if not scopes or not status_due(now):
        return []
    runs: list[SyncRun] = []
    for season, week in scopes:
        try:
            runs.append(
                run_sync(
                    SyncRun.Kind.STATUS,
                    season,
                    week,
                    resources=[GAMES],
                    scheduled=True,
                )
            )
        except SyncAlreadyRunningError:
            logger.info("Status sync deferred: another sync is running")
            break
    return runs
