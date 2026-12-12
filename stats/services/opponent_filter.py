"""Limit a team's game stats to Power 4 or same-conference opponents (#552).

A filter is built for one team season. Membership is always read from the
opponent's ``TeamSeason`` in that season (never a current or hard-coded team
list), so realignment cannot rewrite a past season.

- **Power 4:** the ACC, Big Ten, Big 12 and SEC, matched on CFBD's conference
  id, plus the Pac-12 through 2023, plus Notre Dame, an independent that plays
  an ACC schedule, as a named exception.
- **Conference:** an opponent in the same conference that season. FBS
  Independents are not a league (the rule in ``conference_strength``), so an
  independent team has no conference opponents.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from django.db.models import Q

if TYPE_CHECKING:
    from stats.services.profile_games import GameLine

# CFBD conference ids, stable across renames.
ACC, BIG_12, BIG_TEN, SEC, PAC_12 = 1, 4, 5, 8, 9
POWER_4_CONFERENCES: frozenset[int] = frozenset({ACC, BIG_12, BIG_TEN, SEC})
# The Pac-12 was a Power conference through its last full season.
PAC_12_LAST_POWER_SEASON = 2023
# Independents that count as Power 4 opponents, by CFBD team id.
POWER_4_INDEPENDENTS: frozenset[int] = frozenset({87})  # Notre Dame


class OpponentScope(StrEnum):
    """Which opponents a team's game stats are limited to."""

    ALL = "all"
    POWER_4 = "p4"
    CONFERENCE = "conference"

    @property
    def description(self) -> str:
        """Return the phrase that follows "games against"."""
        return {
            OpponentScope.ALL: "all opponents",
            OpponentScope.POWER_4: "Power 4 opponents",
            OpponentScope.CONFERENCE: "conference opponents",
        }[self]


def parse_scope(value: str | None) -> OpponentScope:
    """Return the scope named by ``value``; anything unknown means all opponents."""
    try:
        return OpponentScope(value or "")
    except ValueError:
        return OpponentScope.ALL


def is_power_4(conference_cfbd_id: int | None, team_cfbd_id: int, season: int) -> bool:
    """Return whether an opponent counts as Power 4 in ``season``."""
    if team_cfbd_id in POWER_4_INDEPENDENTS:
        return True
    if conference_cfbd_id in POWER_4_CONFERENCES:
        return True
    return conference_cfbd_id == PAC_12 and season <= PAC_12_LAST_POWER_SEASON


def power_4_conference_ids(season: int) -> frozenset[int]:
    """Return the CFBD ids of the conferences that count as Power 4 in ``season``."""
    if season <= PAC_12_LAST_POWER_SEASON:
        return POWER_4_CONFERENCES | {PAC_12}
    return POWER_4_CONFERENCES


def power_4_condition(season: int, prefix: str = "") -> Q:
    """Return the ORM condition matching ``is_power_4`` for ``season``.

    ``prefix`` is the path to a ``TeamSeason`` (for example ``team_season__``),
    so the leaderboard filters by the same rule as the opponent filter.
    """
    return Q(
        **{f"{prefix}conference__cfbd_id__in": power_4_conference_ids(season)}
    ) | Q(**{f"{prefix}team__cfbd_id__in": POWER_4_INDEPENDENTS})


def is_independent(conference_name: str) -> bool:
    """Return whether a conference name is CFBD's grouping of independents."""
    return "independent" in conference_name.lower()


@dataclass(frozen=True, slots=True, kw_only=True)
class OpponentFilter:
    """Accepts the games of one team season against the chosen opponents."""

    scope: OpponentScope
    season: int
    conference_cfbd_id: int | None
    conference_name: str

    def accepts(self, line: GameLine) -> bool:
        """Return whether the game against ``line.opponent`` is kept."""
        if self.scope == OpponentScope.POWER_4:
            return is_power_4(
                line.opponent_conference_cfbd_id, line.opponent_cfbd_id, self.season
            )
        if self.scope == OpponentScope.CONFERENCE:
            return (
                self.conference_cfbd_id is not None
                and not is_independent(self.conference_name)
                and line.opponent_conference_cfbd_id == self.conference_cfbd_id
            )
        return True
