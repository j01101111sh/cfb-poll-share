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


def out_of_range(unit: str, value: float) -> bool:
    """Return whether ``value`` is not finite or lies outside the unit's range."""
    if not math.isfinite(value):
        return True
    low, high = RANGES[unit]
    return not low <= value <= high
