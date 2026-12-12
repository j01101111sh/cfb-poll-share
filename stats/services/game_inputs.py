"""Per-game values that the box score only gives indirectly (#570).

CFBD's box score has no "yards allowed" or "plays" row. For one game they come
from what is stored:

- **Allowed stats** are the opponent's own number in that game (the yards it
  gained are the yards this team allowed).
- **Plays** are rushing attempts plus pass attempts, as the NCAA counts them
  (a sack is a rushing attempt). The defence's plays are the opponent's.

Season totals still come from CFBD's season stats; the plays above can differ
from the advanced-stats count by a handful of snaps, so a per-game figure is a
close read, not the same number to the last decimal.
"""

from collections.abc import Mapping

# Stat key -> the key the opponent records in the same game.
OPPONENT_SOURCES: dict[str, str] = {
    "team.total_yards_allowed": "team.total_yards",
    "team.passing_yards_allowed": "team.passing_yards",
    "team.rushing_yards_allowed": "team.rushing_yards",
}

# Plays are the sum of these two stored stats, own side or the opponent's.
PLAY_PARTS: tuple[str, str] = ("team.rushing_attempts", "team.pass_attempts")
OWN_PLAYS = "team.off_plays"
OPPONENT_PLAYS = "team.def_plays"


def source_keys(keys: set[str]) -> set[str]:
    """Return the stored keys to read, for either side, to build ``keys``."""
    wanted: set[str] = set()
    for key in keys:
        if key in OPPONENT_SOURCES:
            wanted.add(OPPONENT_SOURCES[key])
        elif key in (OWN_PLAYS, OPPONENT_PLAYS):
            wanted.update(PLAY_PARTS)
        else:
            wanted.add(key)
    return wanted


def game_values(
    keys: set[str], own: Mapping[str, float], other: Mapping[str, float]
) -> dict[str, float]:
    """Return the value of each of ``keys`` in one game, leaving out gaps.

    ``own`` and ``other`` are the stored box-score values of the team and its
    opponent in the game.
    """
    values: dict[str, float] = {}
    for key in keys:
        if key in OPPONENT_SOURCES:
            found = other.get(OPPONENT_SOURCES[key])
        elif key in (OWN_PLAYS, OPPONENT_PLAYS):
            side = own if key == OWN_PLAYS else other
            parts = [side.get(part) for part in PLAY_PARTS]
            found = None if None in parts else sum(p for p in parts if p is not None)
        else:
            found = own.get(key)
        if found is not None:
            values[key] = found
    return values
