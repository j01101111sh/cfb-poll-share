"""Plausible value ranges for stored stats, by unit.

A range is deliberately wide: it catches parsing slips (a percentage stored as
a fraction times 100, a count in the millions, NaN) and not a bad season.
"""

import math

from stats.models import StatUnit

# Inclusive (low, high) bounds for one season-long value, by unit.
RANGES: dict[str, tuple[float, float]] = {
    StatUnit.COUNT: (0, 100_000),
    StatUnit.YARDS: (-1_000, 25_000),
    StatUnit.POINTS: (0, 3_000),
    StatUnit.PERCENT: (0, 100),
    StatUnit.FRACTION: (0, 1),
    StatUnit.PPA: (-5, 5),
    StatUnit.SECONDS: (0, 100_000),
}

# Stats whose natural range differs from their unit's, keyed by stat key: season
# totals share the ``ppa`` unit with per-play averages but are sums over roughly
# a thousand plays, and ratings can be negative.
KEY_RANGES: dict[str, tuple[float, float]] = {
    "team.off_total_ppa": (-5_000, 5_000),
    "team.def_total_ppa": (-5_000, 5_000),
    "team.off_successful_ppa": (-5_000, 5_000),
    "team.def_successful_ppa": (-5_000, 5_000),
    "team.off_passing_total_ppa": (-5_000, 5_000),
    "team.def_passing_total_ppa": (-5_000, 5_000),
    "team.off_rushing_total_ppa": (-5_000, 5_000),
    "team.def_rushing_total_ppa": (-5_000, 5_000),
    "team.def_passing_downs_total_ppa": (-5_000, 5_000),
    # SP+ is a margin against an average team, so below-average teams are
    # negative; the ``points`` unit alone would flag them all.
    "team.sp_rating": (-100, 100),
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
