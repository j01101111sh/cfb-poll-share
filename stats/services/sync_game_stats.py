"""Sync game-level team and player box-score stats from CFBD.

Two endpoints, one request each per ``(season type, week)``:
``/games/teams`` and ``/games/players``. Each game's values are stored as
``TeamGameStat`` and ``PlayerGameStat`` rows keyed to ``StatDefinition``
(ADR 0005). Which fields feed which definitions is in ``game_stat_sources``.

Which weeks are requested:

- A run narrowed to a week refetches that week, so a stat correction flows
  through. The rows of every game the response covers are replaced: changed
  values are rewritten, and rows CFBD no longer reports are deleted.
- A whole-season run fetches only the weeks that hold a completed game with no
  stored stats yet, so a backfill is cheap and a rerun costs nothing.

Games are matched by CFBD id to stored ``Game`` rows; a game the games sync has
not stored is skipped and counted. A player missing from the roster gets a
``Player`` and a ``PlayerSeason`` (blank position) created from the game row,
so a box score is never dropped for a walk-on.
"""

import logging
import re
from collections import Counter
from dataclasses import dataclass, field

from django.db import transaction

from core.services import features
from stats.models import (
    Game,
    Player,
    PlayerGameStat,
    PlayerSeason,
    StatDefinition,
    TeamGameStat,
)
from stats.services.cfbd_client import JSONValue
from stats.services.cfbd_errors import CfbdNoContentError, CfbdRequestError
from stats.services.diff_upsert import UpsertCounts, diff_upsert, unique_by_key
from stats.services.game_efficiency import EFFICIENCY_KEYS
from stats.services.game_stat_sources import (
    IGNORED_PLAYER_GAME_TYPES,
    IGNORED_TEAM_GAME_FIELDS,
    PLAYER_GAME_STATS,
    TEAM_GAME_STATS,
    Target,
    target_keys,
)
from stats.services.sync_registry import (
    GAMES,
    PLAYER_STATS_FEATURE,
    PLAYERS,
    TEAMS,
    SyncContext,
    SyncResult,
    registry,
)
from stats.services.sync_units import PartialSyncError

logger = logging.getLogger(__name__)

GAME_STATS = "game_stats"
TEAM_ENDPOINT = "/games/teams"
PLAYER_ENDPOINT = "/games/players"

_PAIR = re.compile(r"^\s*(\d+)\s*[-/]\s*(\d+)\s*$")
_CLOCK = re.compile(r"^\s*(\d+):(\d{2})\s*$")

# A (season type, week) pair, as CFBD takes them.
type WeekKey = tuple[str, int]


@dataclass(slots=True)
class _Tally:
    """Counts a run logs at the end."""

    unknown_game: int = 0
    unmatched_team: int = 0
    unknown_fields: Counter[str] = field(default_factory=Counter)


def parse_values(raw: JSONValue, target: Target) -> list[tuple[str, float]]:
    """Return ``(definition key, value)`` pairs for one raw CFBD stat text.

    Numbers are read as is, ``"31:22"`` becomes seconds, and a pair such as
    ``"12-20"`` or ``"3/4"`` becomes two values. Text that does not fit
    (``"--"``, null, the wrong shape for the target) yields nothing.
    """
    if isinstance(raw, bool) or raw is None:
        return []
    keys = target_keys(target)
    text = str(raw).strip()
    if len(keys) == 2:
        pair = _PAIR.match(text)
        return [(keys[0], float(pair[1])), (keys[1], float(pair[2]))] if pair else []
    clock = _CLOCK.match(text)
    try:
        value = int(clock[1]) * 60 + int(clock[2]) if clock else float(text)
    except ValueError:
        return []
    # float("nan") and float("inf") parse, but are not stats.
    return (
        [(keys[0], float(value))]
        if value == value and abs(value) != float("inf")
        else []
    )


def _definitions() -> dict[str, StatDefinition]:
    """Map key to every live, synced stat definition."""
    return {
        d.key: d
        for d in StatDefinition.objects.filter(is_derived=False, deprecated=False)
    }


def _dicts(value: JSONValue) -> list[dict[str, JSONValue]]:
    """Return the objects in ``value`` if it is a list, else nothing."""
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _games_to_sync(context: SyncContext) -> list[WeekKey]:
    """Return the ``(season type, week)`` pairs this run should request."""
    completed = Game.objects.filter(season_id=context.season, completed=True)
    if context.week is not None:
        pairs = completed.filter(week=context.week)
    else:
        # Backfill: only weeks with a completed game that has no stats yet.
        pairs = completed.filter(team_stats__isnull=True)
    return list(
        pairs.order_by("season_type", "week")
        .values_list("season_type", "week")
        .distinct()
    )


def _side_of(
    game: Game, entry: dict[str, JSONValue], team_id: int | None
) -> int | None:
    """Return the ``TeamSeason`` id of the side of ``game`` that ``entry`` is.

    Matches by CFBD team id when the entry has one, else by ``homeAway``.
    """
    home, away = game.home_team_season, game.away_team_season
    if team_id is not None:
        for team_season in (home, away):
            if team_season.team.cfbd_id == team_id:
                return team_season.pk
    side = entry.get("homeAway")
    if side == "home":
        return home.pk
    if side == "away":
        return away.pk
    return None


def _team_rows(
    body: JSONValue,
    games: dict[int, Game],
    definitions: dict[str, StatDefinition],
    tally: _Tally,
) -> tuple[list[TeamGameStat], set[int]]:
    """Build team stat rows from a ``/games/teams`` body.

    Returns the rows and the ids of the stored games the body covered.
    """
    rows: list[TeamGameStat] = []
    covered: set[int] = set()
    for item in _dicts(body):
        raw_id = item.get("id")
        game = games.get(raw_id) if isinstance(raw_id, int) else None
        if game is None:
            tally.unknown_game += 1
            continue
        covered.add(game.pk)
        for entry in _dicts(item.get("teams")):
            raw_team = entry.get("teamId")
            team_id = raw_team if isinstance(raw_team, int) else None
            team_season_id = _side_of(game, entry, team_id)
            if team_season_id is None:
                tally.unmatched_team += 1
                continue
            for stat in _dicts(entry.get("stats")):
                category = stat.get("category")
                target = (
                    TEAM_GAME_STATS.get(category) if isinstance(category, str) else None
                )
                if target is None:
                    if category not in IGNORED_TEAM_GAME_FIELDS:
                        tally.unknown_fields[f"{category}"] += 1
                    continue
                for key, value in parse_values(stat.get("stat"), target):
                    if key in definitions:
                        rows.append(
                            TeamGameStat(
                                game=game,
                                team_season_id=team_season_id,
                                stat_definition=definitions[key],
                                value=value,
                            )
                        )
    return unique_by_key(
        rows, ["game_id", "team_season_id", "stat_definition_id"]
    ), covered


@dataclass(frozen=True, slots=True)
class _PlayerValue:
    """One parsed player stat, before its ``PlayerSeason`` exists."""

    game: Game
    team_season_id: int
    cfbd_id: str
    name: str
    key: str
    value: float


def _player_values(
    body: JSONValue,
    games: dict[int, Game],
    definitions: dict[str, StatDefinition],
    tally: _Tally,
) -> tuple[list[_PlayerValue], set[int]]:
    """Parse a ``/games/players`` body into player values and covered game ids."""
    values: list[_PlayerValue] = []
    covered: set[int] = set()
    for item in _dicts(body):
        raw_id = item.get("id")
        game = games.get(raw_id) if isinstance(raw_id, int) else None
        if game is None:
            tally.unknown_game += 1
            continue
        covered.add(game.pk)
        for entry in _dicts(item.get("teams")):
            team_season_id = _side_of(game, entry, None)
            if team_season_id is None:
                tally.unmatched_team += 1
                continue
            for category in _dicts(entry.get("categories")):
                cat_name = category.get("name")
                for stat_type in _dicts(category.get("types")):
                    type_name = stat_type.get("name")
                    target = (
                        PLAYER_GAME_STATS.get((cat_name, type_name))
                        if isinstance(cat_name, str) and isinstance(type_name, str)
                        else None
                    )
                    if target is None:
                        if type_name not in IGNORED_PLAYER_GAME_TYPES:
                            tally.unknown_fields[f"{cat_name}/{type_name}"] += 1
                        continue
                    for athlete in _dicts(stat_type.get("athletes")):
                        raw_player = athlete.get("id")
                        name = athlete.get("name")
                        if raw_player is None or not isinstance(name, str):
                            continue
                        for key, value in parse_values(athlete.get("stat"), target):
                            if key in definitions:
                                values.append(
                                    _PlayerValue(
                                        game,
                                        team_season_id,
                                        str(raw_player),
                                        name.strip(),
                                        key,
                                        value,
                                    )
                                )
    return values, covered


def _stored_player_seasons(
    season: int, cfbd_ids: set[str]
) -> dict[tuple[str, int], int]:
    """Map ``(player cfbd id, team season id)`` to stored ``PlayerSeason`` ids."""
    stored: dict[tuple[str, int], int] = {}
    for pk, cfbd_id, team_season_id in PlayerSeason.objects.filter(
        season_id=season, player__cfbd_id__in=cfbd_ids
    ).values_list("pk", "player__cfbd_id", "team_season_id"):
        stored[(str(cfbd_id), int(team_season_id))] = int(pk)
    return stored


def _player_seasons(
    season: int, values: list[_PlayerValue]
) -> dict[tuple[str, int], int]:
    """Map ``(player cfbd id, team season id)`` to a ``PlayerSeason`` id.

    Creates the ``Player`` and ``PlayerSeason`` rows a roster did not list.
    """
    wanted = {(v.cfbd_id, v.team_season_id): v.name for v in values}
    ids = {cfbd_id for cfbd_id, _ in wanted}
    known = {p.cfbd_id: p.pk for p in Player.objects.filter(cfbd_id__in=ids)}
    new_players = [
        Player(cfbd_id=cfbd_id, name=name)
        for (cfbd_id, _), name in wanted.items()
        if cfbd_id not in known
    ]
    if new_players:
        Player.objects.bulk_create(
            unique_by_key(new_players, ["cfbd_id"]), ignore_conflicts=True
        )
        known = {p.cfbd_id: p.pk for p in Player.objects.filter(cfbd_id__in=ids)}
    existing = _stored_player_seasons(season, ids)
    missing = [
        PlayerSeason(player_id=known[cfbd_id], season_id=season, team_season_id=ts)
        for cfbd_id, ts in wanted
        if (cfbd_id, ts) not in existing
    ]
    if missing:
        PlayerSeason.objects.bulk_create(missing, ignore_conflicts=True)
        logger.info(
            "Created %d PlayerSeason rows for players not on a roster", len(missing)
        )
        existing = _stored_player_seasons(season, ids)
    return existing


def _replace[M: TeamGameStat | PlayerGameStat](
    model: type[M],
    game_ids: set[int],
    rows: list[M],
    owner: str,
) -> UpsertCounts:
    """Make the stored rows of ``game_ids`` equal ``rows``.

    Changed and new rows are upserted; stored rows the response no longer
    contains are deleted.
    """
    stored = model.objects.filter(game_id__in=game_ids)
    if model is TeamGameStat:
        # Efficiency counts come from another sync (sync_game_advanced).
        stored = stored.exclude(stat_definition__key__in=EFFICIENCY_KEYS)
    counts = diff_upsert(
        stored,
        rows,
        key_fields=["game", owner, "stat_definition"],
        update_fields=["value"],
    )
    keep = {(r.game_id, getattr(r, f"{owner}_id"), r.stat_definition_id) for r in rows}
    stale = [
        pk
        for pk, game_id, owner_id, definition_id in stored.values_list(
            "pk", "game_id", f"{owner}_id", "stat_definition_id"
        )
        if (game_id, owner_id, definition_id) not in keep
    ]
    if stale:
        model.objects.filter(pk__in=stale).delete()
        logger.info(
            "%s: removed %d rows CFBD no longer reports", model.__name__, len(stale)
        )
    return UpsertCounts(counts.inserted, counts.updated + len(stale), counts.unchanged)


def _log_tally(tally: _Tally, endpoint: str) -> None:
    """Log what a response held that was not stored."""
    if tally.unknown_game:
        logger.warning(
            "CFBD %s: %d games are not stored; skipped", endpoint, tally.unknown_game
        )
    if tally.unmatched_team:
        logger.warning(
            "CFBD %s: %d teams matched neither side; skipped",
            endpoint,
            tally.unmatched_team,
        )
    if tally.unknown_fields:
        logger.warning(
            "CFBD %s has %d field(s) with no StatDefinition mapping, not stored: %s",
            endpoint,
            len(tally.unknown_fields),
            ", ".join(sorted(tally.unknown_fields)),
        )


def sync_game_stats(context: SyncContext) -> SyncResult:
    """Sync team and player game stats for ``context.season``.

    Costs two CFBD calls per requested ``(season type, week)``: about 32 for a
    full season of 15 regular weeks and one postseason week, and 2 for a single
    week. Needs the season's games, teams and rosters, so they run first.
    """
    pairs = _games_to_sync(context)
    if not pairs:
        logger.info(
            "No game stats to sync for %d week %s", context.season, context.week
        )
        return SyncResult()

    # With player stats off the box-score sync makes half its calls: no
    # /games/players and no player rows.
    with_players = features.is_enabled(PLAYER_STATS_FEATURE)
    definitions = _definitions()
    games = {
        g.cfbd_id: g
        for g in Game.objects.filter(
            season_id=context.season, completed=True
        ).select_related("home_team_season__team", "away_team_season__team")
    }
    written = 0
    weeks: set[int] = set()
    team_tally, player_tally = _Tally(), _Tally()
    for season_type, week in pairs:
        unit = f"{season_type}:{week}"
        if context.units.is_done(GAME_STATS, unit):
            # A resumed run already stored this week.
            continue
        params = {"year": context.season, "week": week, "seasonType": season_type}
        try:
            team_body = context.client.get(TEAM_ENDPOINT, params)
            player_body = (
                context.client.get(PLAYER_ENDPOINT, params) if with_players else None
            )
        except CfbdNoContentError:
            # CFBD has no box scores for this week: nothing to store, not a failure.
            logger.info("CFBD has no game stats for %d %s", context.season, unit)
            context.units.mark_done(GAME_STATS, unit)
            continue
        except CfbdRequestError as error:
            # A bad week must not stop the others; a resume retries only it.
            context.units.mark_failed(GAME_STATS, unit, str(error))
            continue
        team_rows, team_games = _team_rows(team_body, games, definitions, team_tally)
        values: list[_PlayerValue] = []
        player_games: set[int] = set()
        if player_body is not None:
            values, player_games = _player_values(
                player_body, games, definitions, player_tally
            )
        with transaction.atomic():
            counts = _replace(TeamGameStat, team_games, team_rows, "team_season")
            player_counts = UpsertCounts()
            if with_players:
                seasons = _player_seasons(context.season, values)
                player_rows = unique_by_key(
                    [
                        PlayerGameStat(
                            game=v.game,
                            player_season_id=seasons[(v.cfbd_id, v.team_season_id)],
                            stat_definition=definitions[v.key],
                            value=v.value,
                        )
                        for v in values
                    ],
                    ["game_id", "player_season_id", "stat_definition_id"],
                )
                player_counts = _replace(
                    PlayerGameStat, player_games, player_rows, "player_season"
                )
        context.units.mark_done(GAME_STATS, unit)
        changed = counts.written + player_counts.written
        written += changed
        if changed:
            weeks.add(week)
    _log_tally(team_tally, TEAM_ENDPOINT)
    _log_tally(player_tally, PLAYER_ENDPOINT)
    failed = context.units.failed(GAME_STATS)
    if failed:
        raise PartialSyncError(GAME_STATS, failed, len(pairs))
    return SyncResult(rows_upserted=written, weeks=frozenset(weeks))


registry.register(
    GAME_STATS,
    sync_game_stats,
    depends_on=[TEAMS, GAMES, PLAYERS],
    season_calls=32,
    week_calls=2,
    player_season_calls=16,
    player_week_calls=1,
)
