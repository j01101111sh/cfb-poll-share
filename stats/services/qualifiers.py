"""Minimum sample sizes: which stat counts a rate's sample and how big it must be.

A rate computed from a handful of plays should not top a leaderboard. Each
``StatDefinition`` names its ``sample_basis`` (games, plays, attempts, carries,
receptions) and a ``default_qualifier_minimum``, which is the full-season
sample. This module turns that into the ``QualifierFilter`` the leaderboard
service understands:

- ``sample_stat_key`` maps the basis to the stat whose value is the sample.
- ``season_progress`` is how much of a full season has been played, so the
  minimum grows as the season does (a 100-attempt minimum is 50 after six of
  twelve games).
- ``resolve_qualifier`` combines the two, or applies a minimum the user typed
  in the filter bar as given.

Everything reads stored facts; nothing here calls CFBD.
"""

import logging
import math
from dataclasses import dataclass

from django.db.models import Max

from stats.models import SampleBasis, StatDefinition, StatEntity, TeamSeasonStat
from stats.services.leaderboard import PLAYER_GAMES_KEY, QualifierFilter

logger = logging.getLogger(__name__)

# Games in a regular season. A minimum is fully in force once this many have
# been played, and scaled down in proportion before that.
FULL_SEASON_GAMES = 12

_TEAM_GAMES_KEY = "team.games"

# Sample stat for each basis, by entity.
_TEAM_SAMPLE_KEYS: dict[str, str] = {
    SampleBasis.GAMES: _TEAM_GAMES_KEY,
    SampleBasis.PLAYS: "team.off_plays",
    SampleBasis.RETURNS: "team.kick_returns",
}
_PLAYER_SAMPLE_KEYS: dict[str, str] = {
    SampleBasis.GAMES: PLAYER_GAMES_KEY,
    SampleBasis.PASS_ATTEMPTS: "player.passing_attempts",
    SampleBasis.RUSH_ATTEMPTS: "player.rushing_carries",
    SampleBasis.RECEPTIONS: "player.receiving_receptions",
    SampleBasis.FIELD_GOAL_ATTEMPTS: "player.field_goals_attempted",
    SampleBasis.PUNTS: "player.punts",
    SampleBasis.RETURNS: "player.kick_returns",
}

# Stats whose sample is not the basis' usual stat: defensive rates count the
# defense's plays, and punt returns count punt returns, not kick returns.
_SAMPLE_OVERRIDES: dict[str, str] = {
    "team.yards_per_play_allowed": "team.def_plays",
    "player.punt_return_average": "player.punt_returns",
    "team.punt_return_average": "team.punt_returns",
}


def sample_stat_key(definition: StatDefinition) -> str | None:
    """Return the key of the stat that counts ``definition``'s sample.

    None means the stat has no minimum sample (basis ``none``) or the basis has
    no stat for that entity.
    """
    if definition.sample_basis == SampleBasis.NONE:
        return None
    override = _SAMPLE_OVERRIDES.get(definition.key)
    if override is not None:
        return override
    if (
        definition.key.startswith("team.def_")
        and definition.sample_basis == SampleBasis.PLAYS
    ):
        # Defensive stats are rates over the defense's plays.
        return "team.def_plays"
    table = (
        _TEAM_SAMPLE_KEYS
        if definition.entity == StatEntity.TEAM
        else _PLAYER_SAMPLE_KEYS
    )
    return table.get(definition.sample_basis)


def season_progress(season_year: int) -> float:
    """Return how much of a full season has been played, from 0 to 1.

    It is the most games any team has played so far (from the stored
    ``team.games`` season stat) over ``FULL_SEASON_GAMES``. A season with no
    games stored counts as complete, so a minimum is never silently waived.
    """
    most = TeamSeasonStat.objects.filter(
        team_season__season_id=season_year, stat_definition__key=_TEAM_GAMES_KEY
    ).aggregate(most=Max("value"))["most"]
    if most is None:
        return 1.0
    return min(1.0, max(0.0, float(most)) / FULL_SEASON_GAMES)


def scaled_minimum(default_minimum: int, progress: float) -> int:
    """Scale a full-season minimum to the games played so far, rounding up."""
    return math.ceil(default_minimum * progress)


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedQualifier:
    """The minimum a leaderboard applies, with what a filter bar needs to show it.

    ``minimum`` is in ``basis`` units and is what ``qualifier`` enforces.
    ``default_minimum`` is the full-season default and ``scaled_default`` that
    default scaled to the games played so far; the filter bar offers the latter
    as the starting value.
    """

    qualifier: QualifierFilter
    basis: str
    minimum: int
    default_minimum: int | None
    scaled_default: int | None
    customized: bool


def resolve_qualifier(
    definition: StatDefinition, season_year: int, minimum: int | None = None
) -> ResolvedQualifier | None:
    """Return the qualifier to rank ``definition`` by, or None for no minimum.

    Args:
        definition: The stat being ranked.
        season_year: The season, which sets how far the default is scaled.
        minimum: A value the user chose, used as given and not scaled. Zero
            turns the minimum off. None means use the default.

    Returns:
        None when the stat has no sample basis, or when the effective minimum
        is zero.
    """
    key = sample_stat_key(definition)
    if key is None:
        return None
    default = definition.default_qualifier_minimum
    scaled = (
        None
        if default is None
        else scaled_minimum(default, season_progress(season_year))
    )
    effective = scaled if minimum is None else minimum
    if effective is None or effective <= 0:
        return None
    return ResolvedQualifier(
        qualifier=QualifierFilter(stat_key=key, minimum=effective),
        basis=definition.sample_basis,
        minimum=effective,
        default_minimum=default,
        scaled_default=scaled,
        customized=minimum is not None and minimum != scaled,
    )
