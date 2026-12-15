"""Sync per-game efficiency counts from CFBD's advanced box score (#578).

One ``/game/box/advanced`` call per game, so this is the costly sync. It is
behind ``FEATURE_GAME_EFFICIENCY`` (off by default) and bounded three ways:

- Only completed games between two FBS teams are requested.
- A game that already has its counts is not requested again, so a rerun costs
  nothing. A run narrowed to a week refetches that week's games instead, so a
  correction at CFBD flows through.
- At most ``GAME_EFFICIENCY_MAX_CALLS_PER_RUN`` calls per run, oldest games
  first, so a backfill is spread over several runs and one run cannot spend the
  monthly quota.

What is stored and how it becomes a rate is in ``game_efficiency``. A game's
efficiency rows are replaced as a set whenever it is resynced.
"""

import logging
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from core.services import features, runtime_settings
from stats.models import (
    ApiCallLog,
    Classification,
    Game,
    StatDefinition,
    TeamGameStat,
)
from stats.services.cfbd_client import JSONValue
from stats.services.cfbd_errors import (
    CfbdNoContentError,
    CfbdQuotaExhaustedError,
    CfbdRequestError,
)
from stats.services.diff_upsert import UpsertCounts, diff_upsert, unique_by_key
from stats.services.game_efficiency import (
    ADVANCED_ENDPOINT,
    EFFICIENCY_KEYS,
    PLAYS,
    SideAdvanced,
    parse_advanced_box,
    team_values,
)
from stats.services.sync_game_stats import GAME_STATS
from stats.services.sync_registry import (
    GAMES,
    TEAMS,
    SyncContext,
    SyncResult,
    registry,
)
from stats.services.sync_units import PartialSyncError

logger = logging.getLogger(__name__)

GAME_ADVANCED = "game_advanced"
FEATURE = "game_efficiency"

# A burst of calls can draw a short 429 (CFBD's rate limit, not the monthly
# quota). Pause between calls, and wait out a throttle this short; a longer
# one is the monthly quota and ends the run as before.
CALL_PAUSE_SECONDS = 1.0
MAX_THROTTLE_WAIT_SECONDS = 300.0


def _eligible_games(season: int, week: int | None) -> QuerySet[Game]:
    """Return the FBS-versus-FBS games a run for ``season`` would request.

    A whole-season run skips games that already have counts; a run narrowed to
    a week refetches that week.
    """
    games = Game.objects.filter(
        season_id=season,
        completed=True,
        home_team_season__classification=Classification.FBS,
        away_team_season__classification=Classification.FBS,
    )
    if week is not None:
        return games.filter(week=week)
    return games.exclude(team_stats__stat_definition__key=PLAYS[0])


# CFBD answers 204 (no data) for some games. A game that did is not asked about
# again until this long after the empty answer: soon for a game that just
# finished, since the data may still be coming, rarely for an older one.
NO_CONTENT_RETRY_RECENT = timedelta(days=7)
NO_CONTENT_RETRY_OLD = timedelta(days=60)
RECENT_GAME_AGE = timedelta(days=30)


def _empty_answers() -> dict[int, datetime]:
    """Return when CFBD last answered 204 for each game, within the longest wait.

    One query over the call log, so a long candidate list costs no more.
    """
    since = timezone.now() - NO_CONTENT_RETRY_OLD
    rows = ApiCallLog.objects.filter(
        endpoint=ADVANCED_ENDPOINT, status_code=204, requested_at__gte=since
    ).values_list("params", "requested_at")
    latest: dict[int, datetime] = {}
    for params, at in rows:
        game_id = params.get("id") if isinstance(params, dict) else None
        if isinstance(game_id, int) and at > latest.get(game_id, since):
            latest[game_id] = at
    return latest


def _waiting(game: Game, empty: dict[int, datetime], now: datetime) -> bool:
    """Return whether ``game`` got a 204 recently enough to leave it alone."""
    answered = empty.get(game.cfbd_id)
    if answered is None:
        return False
    recent = game.start_date is None or now - game.start_date < RECENT_GAME_AGE
    wait = NO_CONTENT_RETRY_RECENT if recent else NO_CONTENT_RETRY_OLD
    return now - answered < wait


def _pending_games(season: int, week: int | None) -> list[Game]:
    """Return the eligible games not in a 204 wait, oldest first.

    A game CFBD recently answered 204 (no data) for is left out until its wait
    is over, so it neither costs a call nor uses up the per-run cap.
    """
    empty = _empty_answers()
    now = timezone.now()
    games = (
        _eligible_games(season, week)
        .select_related("home_team_season__team", "away_team_season__team")
        .distinct()
        .order_by("start_date", "pk")
    )
    return [g for g in games if not _waiting(g, empty, now)]


def games_to_sync(context: SyncContext, limit: int) -> list[Game]:
    """Return the FBS-versus-FBS games this run should request, oldest first.

    At most ``limit`` games; see ``_pending_games``.
    """
    return _pending_games(context.season, context.week)[:limit]


def estimate_calls(season: int, week: int | None = None) -> int:
    """Return the calls a run for ``season`` (and ``week``) would make.

    One per eligible game, capped at ``GAME_EFFICIENCY_MAX_CALLS_PER_RUN``, and
    0 while the feature is off. A season with no games stored yet (a backfill
    loads them earlier in the same run) is priced at the cap, the most one run
    can spend.
    """
    if not features.is_enabled(FEATURE):
        return 0
    limit = runtime_settings.get_int("GAME_EFFICIENCY_MAX_CALLS_PER_RUN")
    if not Game.objects.filter(season_id=season).exists():
        return limit
    return min(len(_pending_games(season, week)), limit)


def _fetch(
    context: SyncContext, game: Game, sleep: Callable[[float], None]
) -> JSONValue:
    """Request one game's advanced box score, waiting out a short throttle once.

    A 429 with a short ``Retry-After`` is CFBD pacing a burst: the client
    records it as an exhausted quota until then, so wait that long and ask again.
    A throttle longer than ``MAX_THROTTLE_WAIT_SECONDS`` is the monthly quota and
    is raised, so the run fails and a later run resumes.
    """
    params = {"id": game.cfbd_id}
    try:
        return context.client.get(ADVANCED_ENDPOINT, params)
    except CfbdQuotaExhaustedError as error:
        wait = (error.exhausted_until - timezone.now()).total_seconds()
        if wait > MAX_THROTTLE_WAIT_SECONDS:
            raise
        logger.warning("CFBD throttled the sync; waiting %.0f s and retrying", wait)
        sleep(max(wait, 0.0) + 1.0)
        return context.client.get(ADVANCED_ENDPOINT, params)


def _game_rows(
    game: Game,
    body: JSONValue,
    definitions: dict[str, StatDefinition],
) -> list[TeamGameStat]:
    """Build the efficiency rows for both teams of ``game`` from one response."""
    sides = parse_advanced_box(body)
    home = sides.get(game.home_team_season.team.school)
    away = sides.get(game.away_team_season.team.school)
    if home is None or away is None:
        logger.warning(
            "CFBD %s for game %s did not name both teams (%s); skipped",
            ADVANCED_ENDPOINT,
            game.cfbd_id,
            ", ".join(sorted(sides)) or "no teams",
        )
        return []
    pairs: list[tuple[int, SideAdvanced, SideAdvanced]] = [
        (game.home_team_season_id, home, away),
        (game.away_team_season_id, away, home),
    ]
    return [
        TeamGameStat(
            game=game,
            team_season_id=team_season_id,
            stat_definition=definitions[key],
            value=value,
        )
        for team_season_id, own, other in pairs
        for key, value in team_values(own, other).items()
        if key in definitions
    ]


def _replace(game: Game, rows: list[TeamGameStat]) -> UpsertCounts:
    """Make the stored efficiency rows of ``game`` equal ``rows``.

    Only efficiency keys are touched; the game's box-score rows stay.
    """
    stored = TeamGameStat.objects.filter(
        game=game, stat_definition__key__in=EFFICIENCY_KEYS
    )
    rows = unique_by_key(rows, ["game_id", "team_season_id", "stat_definition_id"])
    counts = diff_upsert(
        stored,
        rows,
        key_fields=["game", "team_season", "stat_definition"],
        update_fields=["value"],
    )
    keep = {(r.team_season_id, r.stat_definition_id) for r in rows}
    stale = [
        pk
        for pk, team_season_id, definition_id in stored.values_list(
            "pk", "team_season_id", "stat_definition_id"
        )
        if (team_season_id, definition_id) not in keep
    ]
    if stale:
        TeamGameStat.objects.filter(pk__in=stale).delete()
    return UpsertCounts(counts.inserted, counts.updated + len(stale), counts.unchanged)


def sync_game_advanced(
    context: SyncContext, sleep: Callable[[float], None] = time.sleep
) -> SyncResult:
    """Sync efficiency counts for ``context.season``, one call per game.

    Does nothing (and calls nothing) while ``FEATURE_GAME_EFFICIENCY`` is off.
    Stops cleanly after ``GAME_EFFICIENCY_MAX_CALLS_PER_RUN`` games; run again
    for the rest. ``sleep`` is injectable so tests do not wait.
    """
    if not features.is_enabled(FEATURE):
        logger.info("Game efficiency sync is switched off; no calls made")
        return SyncResult()
    limit = runtime_settings.get_int("GAME_EFFICIENCY_MAX_CALLS_PER_RUN")
    games = games_to_sync(context, limit)
    if not games:
        logger.info(
            "No games need efficiency stats for %d week %s",
            context.season,
            context.week,
        )
        return SyncResult()
    definitions = {
        d.key: d for d in StatDefinition.objects.filter(key__in=EFFICIENCY_KEYS)
    }
    written = 0
    weeks: set[int] = set()
    requested = 0
    for game in games:
        unit = str(game.cfbd_id)
        if context.units.is_done(GAME_ADVANCED, unit):
            # A resumed run already stored this game.
            continue
        if requested:
            sleep(CALL_PAUSE_SECONDS)
        requested += 1
        try:
            body = _fetch(context, game, sleep)
        except CfbdNoContentError:
            # CFBD has no advanced box score for this game (yet): not an error.
            # The 204 is in the call log, which keeps it out of the next runs.
            logger.info("CFBD has no advanced box score for game %s", game.cfbd_id)
            context.units.mark_done(GAME_ADVANCED, unit)
            continue
        except CfbdRequestError as error:
            # One game CFBD rejects must not stop the rest; a resume retries it.
            context.units.mark_failed(GAME_ADVANCED, unit, str(error))
            continue
        rows = _game_rows(game, body, definitions)
        if not rows:
            context.units.mark_done(GAME_ADVANCED, unit)
            continue
        with transaction.atomic():
            counts = _replace(game, rows)
        context.units.mark_done(GAME_ADVANCED, unit)
        if counts.written:
            written += counts.written
            weeks.add(game.week)
    failed = context.units.failed(GAME_ADVANCED)
    if failed:
        raise PartialSyncError(GAME_ADVANCED, failed, len(games))
    logger.info(
        "Game efficiency: %d games requested, %d rows written", len(games), written
    )
    return SyncResult(rows_upserted=written, weeks=frozenset(weeks))


# Calls depend on the feature switch, the games stored and the per-run cap, so
# the fixed counts are 0 (first-sync and weekly estimates) and the wizard and
# backfill plans use ``estimate_calls``; docs/game-efficiency.md has the cost.
registry.register(
    GAME_ADVANCED,
    sync_game_advanced,
    depends_on=[TEAMS, GAMES, GAME_STATS],
    season_calls=0,
    week_calls=0,
    estimate=estimate_calls,
)
