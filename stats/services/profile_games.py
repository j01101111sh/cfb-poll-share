"""Game-by-game lines of one team or player: the base of splits and trends.

Profiles and the comparator (E11) share these loaders. Every function costs a
fixed number of queries however many games or stats are asked for:

- team log: stat definitions, games, and box-score rows (3 queries)
- player log: stat definitions, the player season, box-score rows, and games
  (4 queries)

Only counted games are read (``game_totals.counted_games``): completed, not
cancelled, scored, and kicked off by ``as_of``. A game that starts after
``as_of`` can never leak into a line, so a model reading a profile as of a
pick's lock time sees no lookahead.

Reading a stat over several games:

- A stored stat is additive, so its ``total`` is the sum over the games and its
  ``value`` is the per-game average. For a team the average is over the games
  that have a value (a missing box-score row is a data gap). For a player it is
  over every game the player has a box-score row in, and a stat the player did
  not record counts as 0.
- A derived team stat (``derived_team_stats.EXPRESSIONS``) is evaluated once
  over the inputs summed across the games, never averaged from per-game
  ratios. Its ``total`` is None and its ``value`` is the stat itself.
- A stat with no game-level rows (rates and season-only stats) has no value.
"""

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from django.db.models import Q

from stats.models import (
    Game,
    PlayerGameStat,
    PlayerSeason,
    StatDefinition,
    StatEntity,
    TeamGameStat,
)
from stats.services.derived_team_stats import EXPRESSIONS, evaluate, input_keys
from stats.services.game_inputs import game_values, source_keys
from stats.services.game_totals import (
    GAME_KEYS,
    GAMES_KEY,
    POINTS_AGAINST_KEY,
    POINTS_FOR_KEY,
    counted_games,
)
from stats.services.opponent_filter import OpponentFilter

logger = logging.getLogger(__name__)


class InvalidProfileQueryError(ValueError):
    """Raised when a profile query names an unknown or mismatched stat."""


class Venue(StrEnum):
    """Where a game was played, from the point of view of the subject."""

    HOME = "home"
    AWAY = "away"
    NEUTRAL = "neutral"


class Result(StrEnum):
    """How a game ended for the subject's team."""

    WIN = "win"
    LOSS = "loss"
    TIE = "tie"


@dataclass(frozen=True, slots=True, kw_only=True)
class GameLine:
    """One counted game from the subject's side.

    ``values`` holds the box-score value of each requested stat that has a row
    for this game (and the inputs derived stats need).
    """

    game_id: int
    cfbd_id: int
    week: int
    season_type: str
    start_date: datetime | None
    opponent: str
    venue: Venue
    conference_game: bool
    opponent_cfbd_id: int
    opponent_conference_cfbd_id: int | None
    opponent_conference: str
    points_for: int
    points_against: int
    values: Mapping[str, float]

    @property
    def result(self) -> Result:
        """Return win, loss or tie from the points."""
        if self.points_for > self.points_against:
            return Result.WIN
        if self.points_for < self.points_against:
            return Result.LOSS
        return Result.TIE


@dataclass(frozen=True, slots=True, kw_only=True)
class StatValue:
    """A stat over some games: its total (additive stats) and its value."""

    total: float | None
    value: float | None


@dataclass(frozen=True, slots=True, kw_only=True)
class GameLog:
    """The lines of one team or player season, oldest game first."""

    entity: str
    definitions: tuple[StatDefinition, ...]
    lines: tuple[GameLine, ...]


def load_definitions(
    entity: str, stat_keys: Collection[str]
) -> tuple[StatDefinition, ...]:
    """Return the definitions of ``stat_keys`` in request order, one query.

    Raises ``InvalidProfileQueryError`` for an unknown stat, a stat of the other
    entity, or a derived stat that has no expression (all derived stats are team
    stats).
    """
    keys = list(dict.fromkeys(stat_keys))
    found = {d.key: d for d in StatDefinition.objects.filter(key__in=keys)}
    for key in keys:
        definition = found.get(key)
        if definition is None:
            raise InvalidProfileQueryError(f"Unknown stat: {key}.")
        if definition.entity != entity:
            raise InvalidProfileQueryError(f"{key} is not a {entity} stat.")
        if definition.is_derived and key not in EXPRESSIONS:
            raise InvalidProfileQueryError(f"{key} cannot be read per game.")
    return tuple(found[key] for key in keys)


def _stored_keys(definitions: Sequence[StatDefinition]) -> set[str]:
    """Return the stored stat keys to read: the stats and derived stats' inputs."""
    keys: set[str] = set()
    for definition in definitions:
        if definition.is_derived:
            keys |= input_keys(EXPRESSIONS[definition.key]) - GAME_KEYS
        else:
            keys.add(definition.key)
    return keys


def _line(game: Game, *, home: bool, values: Mapping[str, float]) -> GameLine:
    """Build the line of ``game`` seen from the home or away side."""
    other = game.away_team_season if home else game.home_team_season
    home_points, away_points = game.home_points or 0, game.away_points or 0
    venue = Venue.NEUTRAL if game.neutral_site else Venue.HOME if home else Venue.AWAY
    return GameLine(
        game_id=game.pk,
        cfbd_id=game.cfbd_id,
        week=game.week,
        season_type=game.season_type,
        start_date=game.start_date,
        opponent=other.team.school,
        venue=venue,
        conference_game=game.conference_game,
        opponent_cfbd_id=other.team.cfbd_id,
        opponent_conference_cfbd_id=(
            other.conference.cfbd_id if other.conference else None
        ),
        opponent_conference=other.conference.name if other.conference else "",
        points_for=home_points if home else away_points,
        points_against=away_points if home else home_points,
        values=values,
    )


def load_team_log(
    team_season_id: int,
    stat_keys: Collection[str],
    *,
    as_of: datetime | None = None,
    opponents: OpponentFilter | None = None,
) -> GameLog:
    """Return a team season's counted games with the requested stats.

    ``opponents`` keeps only the games against the opponents it accepts.
    """
    definitions = load_definitions(StatEntity.TEAM, stat_keys)
    games = list(
        counted_games(as_of)
        .filter(
            Q(home_team_season_id=team_season_id)
            | Q(away_team_season_id=team_season_id)
        )
        .select_related(
            "home_team_season__team",
            "away_team_season__team",
            "home_team_season__conference",
            "away_team_season__conference",
        )
        .order_by("start_date", "cfbd_id")
    )
    wanted = _stored_keys(definitions)
    sides = {g.pk: (g.home_team_season_id, g.away_team_season_id) for g in games}
    team_seasons = {t for pair in sides.values() for t in pair}
    # Both sides' rows, so allowed stats can read the opponent's number.
    rows = TeamGameStat.objects.filter(
        team_season_id__in=team_seasons,
        game_id__in=list(sides),
        stat_definition__key__in=source_keys(wanted),
    ).values_list("game_id", "team_season_id", "stat_definition__key", "value")
    stored: dict[tuple[int, int], dict[str, float]] = {}
    for game_id, side_id, key, value in rows:
        stored.setdefault((game_id, side_id), {})[key] = value
    values: dict[int, dict[str, float]] = {}
    for game_id, (home_id, away_id) in sides.items():
        mine, theirs = (
            (home_id, away_id) if home_id == team_season_id else (away_id, home_id)
        )
        values[game_id] = game_values(
            wanted, stored.get((game_id, mine), {}), stored.get((game_id, theirs), {})
        )
    lines = tuple(
        line
        for line in (
            _line(g, home=g.home_team_season_id == team_season_id, values=values[g.pk])
            for g in games
        )
        if opponents is None or opponents.accepts(line)
    )
    logger.debug("Team log %d: %d games", team_season_id, len(lines))
    return GameLog(entity=StatEntity.TEAM, definitions=definitions, lines=lines)


def load_player_log(
    player_season_id: int,
    stat_keys: Collection[str],
    *,
    as_of: datetime | None = None,
) -> GameLog:
    """Return a player season's counted games with the requested stats.

    A game is in the log when the player has any box-score row for it.
    """
    definitions = load_definitions(StatEntity.PLAYER, stat_keys)
    wanted = {d.key for d in definitions}
    season = (
        PlayerSeason.objects.filter(pk=player_season_id)
        .values_list("team_season_id", flat=True)
        .first()
    )
    if season is None:
        return GameLog(entity=StatEntity.PLAYER, definitions=definitions, lines=())
    team_season_id = season
    values: dict[int, dict[str, float]] = {}
    rows = PlayerGameStat.objects.filter(
        player_season_id=player_season_id,
        game__in=counted_games(as_of).values("pk"),
    ).values_list("game_id", "stat_definition__key", "value")
    for game_id, key, value in rows:
        bucket = values.setdefault(game_id, {})
        if key in wanted:
            bucket[key] = value
    games = (
        Game.objects.filter(pk__in=list(values))
        .select_related(
            "home_team_season__team",
            "away_team_season__team",
            "home_team_season__conference",
            "away_team_season__conference",
        )
        .order_by("start_date", "cfbd_id")
    )
    lines = tuple(
        _line(g, home=g.home_team_season_id == team_season_id, values=values[g.pk])
        for g in games
    )
    logger.debug("Player log %d: %d games", player_season_id, len(lines))
    return GameLog(entity=StatEntity.PLAYER, definitions=definitions, lines=lines)


def summarize(
    lines: Sequence[GameLine], definition: StatDefinition, *, player: bool
) -> StatValue:
    """Read ``definition`` over ``lines``; see the module docstring for the rules."""
    if definition.is_derived:
        inputs: dict[str, float] = {}
        for key in input_keys(EXPRESSIONS[definition.key]) - GAME_KEYS:
            have = [line.values[key] for line in lines if key in line.values]
            if have:
                inputs[key] = sum(have)
        if lines:
            inputs[GAMES_KEY] = inputs["team.games"] = float(len(lines))
            inputs[POINTS_FOR_KEY] = float(sum(ln.points_for for ln in lines))
            inputs[POINTS_AGAINST_KEY] = float(sum(ln.points_against for ln in lines))
        return StatValue(
            total=None, value=evaluate(EXPRESSIONS[definition.key], inputs)
        )
    have = [
        line.values[definition.key] for line in lines if definition.key in line.values
    ]
    if player:
        if not lines:
            return StatValue(total=None, value=None)
        total = float(sum(have))
        return StatValue(total=total, value=total / len(lines))
    if not have:
        return StatValue(total=None, value=None)
    total = float(sum(have))
    return StatValue(total=total, value=total / len(have))
