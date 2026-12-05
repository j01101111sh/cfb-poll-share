"""Warnings for rankings that count the same thing twice.

Pure, like the scoring engine: it takes the team-by-stat matrix and plain
descriptions of the stats, and returns warnings. It never blocks; blocking
(duplicate stats, a total weight of 0) happens when the weights are normalized
in ``rankings.services.scoring``.

Checks, in the order the warnings are returned:

- ``same_family``: two stats share a ``StatDefinition.family``.
- ``cancel``: two stats pull in opposite directions. Either they share a family
  but have opposite polarity, or, once polarity is applied, their cohort
  correlation is at or below ``-correlation_threshold``.
- ``correlated``: once polarity is applied, the cohort correlation is at or
  above ``correlation_threshold``. A pair is reported once: a shared family
  already says it, so ``correlated`` is skipped for pairs in ``same_family``.
- ``low_coverage``: fewer than ``min_coverage`` of the cohort has a value.

The cohort is every team in the matrix. Correlation uses the teams that have
both values, and is skipped when fewer than ``MIN_CORRELATION_TEAMS`` do or when
either stat has no spread.
"""

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

logger = logging.getLogger(__name__)

DEFAULT_CORRELATION_THRESHOLD = 0.9
DEFAULT_MIN_COVERAGE = 0.8
MIN_CORRELATION_TEAMS = 5

# A variance below this share of the squared scale counts as no spread.
_ZERO_SPREAD_RELATIVE = 1e-12


class StatWarningCode(StrEnum):
    """What a stat warning is about, so the UI can group and style them."""

    SAME_FAMILY = "same_family"
    CANCEL = "cancel"
    CORRELATED = "correlated"
    LOW_COVERAGE = "low_coverage"


@dataclass(frozen=True, slots=True)
class StatInfo:
    """What the checks need to know about one stat."""

    key: str
    higher_is_better: bool = True
    label: str = ""
    family: str = ""

    @property
    def name(self) -> str:
        """Return the label for messages, or the key when there is none."""
        return self.label or self.key


@dataclass(frozen=True, slots=True)
class StatWarning:
    """One warning, naming the stats involved so the UI can show it beside them."""

    code: StatWarningCode
    stat_keys: tuple[str, ...]
    message: str
    correlation: float | None = None


def pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Return Pearson's r, or ``None`` when either side has no spread."""
    n = len(xs)
    if n < 2 or n != len(ys):
        return None
    mean_x = math.fsum(xs) / n
    mean_y = math.fsum(ys) / n
    var_x = math.fsum((x - mean_x) ** 2 for x in xs)
    var_y = math.fsum((y - mean_y) ** 2 for y in ys)
    scale_x = max(abs(x) for x in xs)
    scale_y = max(abs(y) for y in ys)
    if (
        var_x <= _ZERO_SPREAD_RELATIVE * scale_x**2 * n
        or var_y <= _ZERO_SPREAD_RELATIVE * scale_y**2 * n
    ):
        return None
    covariance = math.fsum(
        (x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)
    )
    # Clamp float noise so r never reads as 1.0000000000000002.
    return max(-1.0, min(1.0, covariance / math.sqrt(var_x * var_y)))


def _coverage_warnings(
    matrix: Mapping[int, Mapping[str, float | None]],
    stats: Sequence[StatInfo],
    min_coverage: float,
) -> list[StatWarning]:
    """Warn for each stat that fewer than ``min_coverage`` of the cohort has."""
    if not matrix:
        return []
    warnings: list[StatWarning] = []
    for stat in stats:
        have = sum(1 for row in matrix.values() if row.get(stat.key) is not None)
        share = have / len(matrix)
        if share < min_coverage:
            warnings.append(
                StatWarning(
                    StatWarningCode.LOW_COVERAGE,
                    (stat.key,),
                    f"{stat.name} has a value for only {share:.0%} of teams "
                    f"({have} of {len(matrix)}), so many teams are scored "
                    "without it.",
                )
            )
    return warnings


def _pair_warnings(
    matrix: Mapping[int, Mapping[str, float | None]],
    first: StatInfo,
    second: StatInfo,
    threshold: float,
) -> list[StatWarning]:
    """Return the family, cancel and correlation warnings for one pair."""
    keys = (first.key, second.key)
    opposite = first.higher_is_better != second.higher_is_better
    same_family = bool(first.family) and first.family == second.family
    if same_family and opposite:
        return [
            StatWarning(
                StatWarningCode.CANCEL,
                keys,
                f"{first.name} and {second.name} measure the same thing from "
                "opposite sides, so they cancel each other out.",
            )
        ]
    if same_family:
        return [
            StatWarning(
                StatWarningCode.SAME_FAMILY,
                keys,
                f"{first.name} and {second.name} measure nearly the same thing "
                "(same family), so this ranking counts it twice.",
            )
        ]
    pairs = [
        (a, b)
        for row in matrix.values()
        if (a := row.get(first.key)) is not None
        and (b := row.get(second.key)) is not None
    ]
    if len(pairs) < MIN_CORRELATION_TEAMS:
        return []
    # Apply polarity first, so r > 0 always means "rewards the same teams".
    sign_a = 1.0 if first.higher_is_better else -1.0
    sign_b = 1.0 if second.higher_is_better else -1.0
    r = pearson([sign_a * a for a, _ in pairs], [sign_b * b for _, b in pairs])
    if r is None or abs(r) < threshold:
        return []
    if r > 0:
        message = (
            f"{first.name} and {second.name} rank teams almost the same way "
            f"(r = {r:.2f}), so this ranking counts it twice."
        )
        return [StatWarning(StatWarningCode.CORRELATED, keys, message, r)]
    message = (
        f"{first.name} and {second.name} rank teams in opposite ways "
        f"(r = {r:.2f}), so they cancel each other out."
    )
    return [StatWarning(StatWarningCode.CANCEL, keys, message, r)]


def check_stats(
    matrix: Mapping[int, Mapping[str, float | None]],
    stats: Sequence[StatInfo],
    *,
    correlation_threshold: float = DEFAULT_CORRELATION_THRESHOLD,
    min_coverage: float = DEFAULT_MIN_COVERAGE,
) -> tuple[StatWarning, ...]:
    """Return warnings for stats that overlap, cancel or cover too few teams."""
    warnings: list[StatWarning] = []
    for index, first in enumerate(stats):
        for second in stats[index + 1 :]:
            warnings.extend(
                _pair_warnings(matrix, first, second, correlation_threshold)
            )
    warnings.extend(_coverage_warnings(matrix, stats, min_coverage))
    for warning in warnings:
        logger.info("Stat check %s: %s", warning.code, warning.message)
    return tuple(warnings)


def warnings_by_stat(
    warnings: Sequence[StatWarning],
) -> dict[str, tuple[StatWarning, ...]]:
    """Group warnings under each stat key they name, for the builder to show."""
    grouped: dict[str, list[StatWarning]] = {}
    for warning in warnings:
        for key in warning.stat_keys:
            grouped.setdefault(key, []).append(warning)
    return {key: tuple(items) for key, items in grouped.items()}
