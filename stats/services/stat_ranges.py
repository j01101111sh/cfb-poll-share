"""Plausible value ranges for stored stats, by unit.

A range is deliberately wide: it catches parsing slips (a percentage stored as
a fraction times 100, a count in the millions, NaN) and not a bad season.
"""

import math

from stats.models import StatUnit

# Inclusive (low, high) bounds for one season-long value, by unit.
RANGES: dict[str, tuple[float, float]] = {
    StatUnit.COUNT: (0, 10_000),
    StatUnit.YARDS: (-1_000, 25_000),
    StatUnit.POINTS: (0, 3_000),
    StatUnit.PERCENT: (0, 100),
    StatUnit.FRACTION: (0, 1),
    StatUnit.PPA: (-5, 5),
    StatUnit.SECONDS: (0, 70_000),
}

# Season-total PPA stats share the ``ppa`` unit with per-play averages but are
# sums over roughly a thousand plays, so real totals stay within about +-1,000.
_TOTAL_PPA_RANGE = (-2_000.0, 2_000.0)
# Per-play and per-carry yardage averages sit between 0 and 100 for a team, and
# a player's average can dip below zero on a handful of plays.
_TEAM_YARDS_AVERAGE_RANGE = (0.0, 100.0)
_PLAYER_YARDS_AVERAGE_RANGE = (-100.0, 100.0)
# No single play goes further than the length of the field. A player whose only
# touches lose yards has a negative longest play, so the floor is below zero.
_LONGEST_PLAY_RANGE = (-40.0, 100.0)
_LONGEST_KICK_RANGE = (0.0, 100.0)

# Stats whose natural range differs from their unit's, keyed by stat key. The
# ranges are generous: they catch parsing slips, not a record-setting season.
KEY_RANGES: dict[str, tuple[float, float]] = {
    "team.off_total_ppa": _TOTAL_PPA_RANGE,
    "team.def_total_ppa": _TOTAL_PPA_RANGE,
    "team.off_successful_ppa": _TOTAL_PPA_RANGE,
    "team.def_successful_ppa": _TOTAL_PPA_RANGE,
    "team.off_passing_total_ppa": _TOTAL_PPA_RANGE,
    "team.def_passing_total_ppa": _TOTAL_PPA_RANGE,
    "team.off_rushing_total_ppa": _TOTAL_PPA_RANGE,
    "team.def_rushing_total_ppa": _TOTAL_PPA_RANGE,
    "team.def_passing_downs_total_ppa": _TOTAL_PPA_RANGE,
    # SP+ is a margin against an average team, so below-average teams are
    # negative; the ``points`` unit alone would flag them all.
    "team.sp_rating": (-100, 100),
    # Points per scoring opportunity: about 3 to 6, and 7 at most in practice.
    "team.off_points_per_opportunity": (0, 8),
    "team.def_points_per_opportunity": (0, 8),
    # Kicking points are field goals (3) and extra points (1). The NCAA season
    # record for a kicker is 157; a team can combine two kickers.
    "player.kicking_points": (0, 200),
    "team.kicking_points": (0, 250),
    # Yardage rate stats, which the ``yards`` unit would otherwise allow up to
    # 25,000.
    "team.off_line_yards": _TEAM_YARDS_AVERAGE_RANGE,
    "team.def_line_yards": _TEAM_YARDS_AVERAGE_RANGE,
    "team.off_second_level_yards": _TEAM_YARDS_AVERAGE_RANGE,
    "team.def_second_level_yards": _TEAM_YARDS_AVERAGE_RANGE,
    "team.off_open_field_yards": _TEAM_YARDS_AVERAGE_RANGE,
    "team.def_open_field_yards": _TEAM_YARDS_AVERAGE_RANGE,
    "team.off_avg_field_position": _TEAM_YARDS_AVERAGE_RANGE,
    "team.def_avg_field_position": _TEAM_YARDS_AVERAGE_RANGE,
    "player.yards_per_punt": _TEAM_YARDS_AVERAGE_RANGE,
    "player.passing_yards_per_attempt": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.rushing_yards_per_carry": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.receiving_yards_per_reception": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.kick_return_average": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.punt_return_average": _PLAYER_YARDS_AVERAGE_RANGE,
    "player.interception_return_average": _PLAYER_YARDS_AVERAGE_RANGE,
    # Longest play of a season.
    "player.rushing_long": _LONGEST_PLAY_RANGE,
    "player.receiving_long": _LONGEST_PLAY_RANGE,
    "player.field_goal_long": _LONGEST_KICK_RANGE,
    "player.punting_long": _LONGEST_KICK_RANGE,
    "player.kick_return_long": _LONGEST_PLAY_RANGE,
    "player.punt_return_long": _LONGEST_PLAY_RANGE,
}


def range_for(unit: str, key: str | None = None) -> tuple[float, float]:
    """Return the inclusive (low, high) range for a stat.

    A range registered for ``key`` takes precedence over the range for ``unit``.
    """
    if key is not None and key in KEY_RANGES:
        return KEY_RANGES[key]
    return RANGES[unit]


def out_of_range(unit: str, value: float, key: str | None = None) -> bool:
    """Return whether ``value`` is not finite or lies outside its allowed range.

    A range registered for ``key`` takes precedence over the range for ``unit``.
    """
    if not math.isfinite(value):
        return True
    low, high = range_for(unit, key)
    return not low <= value <= high
