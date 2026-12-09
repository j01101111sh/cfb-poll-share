"""The scoring engine: a team-by-stat matrix in, ranks out.

This module is pure. It makes no ORM calls and reads no settings, so it can be
tested and property-tested on plain numbers. Callers (E7-03 onward) build the
matrix from the warehouse and the components from a ``RankingConfig``.

How a score is made:

1. Teams missing too much are dropped (see ``MissingPolicy`` below).
2. Each stat is normalized across the remaining cohort, as a z-score (cohort
   mean, population standard deviation) or as a percentile (0 to 100, ties get
   the average rank).
3. A stat where lower is better is inverted: ``z`` becomes ``-z`` and ``p``
   becomes ``100 - p``. After this step, higher always means better.
4. Missing values are filled in by the missing-value policy.
5. Weights are normalized to sum to 1. A team's composite is the sum of
   ``weight * normalized value``, and each term is reported as that component's
   contribution.
6. Teams are ranked best first. Tied composites share a rank, and the next rank
   skips ahead (1, 2, 2, 4).
"""

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from rankings.models.ranking_config import MissingPolicy, Normalization
from rankings.services.stat_checks import (
    DEFAULT_CORRELATION_THRESHOLD,
    DEFAULT_MIN_COVERAGE,
    StatInfo,
    StatWarning,
    check_stats,
)

logger = logging.getLogger(__name__)

# Composites closer than this are treated as tied, so float noise from summing
# in a different order never splits a tie.
TIE_TOLERANCE = 1e-9

# A spread below this share of the largest absolute value counts as zero. It is
# relative, so rescaling a stat never changes which stats have no spread.
ZERO_SPREAD_RELATIVE = 1e-12

Z_MIDPOINT = 0.0
PERCENTILE_MIDPOINT = 50.0


class InvalidScoringInputError(ValueError):
    """The components, options or matrix cannot be scored."""


@dataclass(frozen=True, slots=True)
class ScoringComponent:
    """One weighted stat in a ranking."""

    key: str
    weight: float | Decimal
    higher_is_better: bool = True


@dataclass(frozen=True, slots=True)
class ScoringOptions:
    """How to normalize stats and what to do about missing values.

    ``max_missing_share`` applies to ``MissingPolicy.EXCLUDE``: a team missing a
    larger share of components than this is left out, and a team at or under
    it is scored as average on the missing ones. The default of 0 leaves out any
    team missing any component. ``AVERAGE`` and ``WORST`` never drop a team
    that has at least one value.
    """

    normalization: Normalization = Normalization.ZSCORE
    missing_policy: MissingPolicy = MissingPolicy.EXCLUDE
    max_missing_share: float = 0.0
    correlation_threshold: float = DEFAULT_CORRELATION_THRESHOLD
    min_coverage: float = DEFAULT_MIN_COVERAGE


@dataclass(frozen=True, slots=True)
class TeamScore:
    """One team's result.

    ``contributions`` maps stat key to ``normalized weight * normalized value``
    and sums to ``composite``. ``imputed`` lists the stat keys that were filled
    in by the missing-value policy (for a formula ranking: the formula itself,
    when its value was filled in). ``inputs`` is only set by formula rankings.
    """

    team_id: int
    composite: float
    rank: int
    contributions: Mapping[str, float]
    imputed: tuple[str, ...] = ()
    # Formula rankings only: the team's value for each stat the formula reads.
    inputs: Mapping[str, float | None] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class StageSummary:
    """One stage of a multi-step ranking: its name and its best teams.

    ``top`` holds ``(team id, the stage's own score)`` best first; ``count`` is
    how many teams the stage scored. ``kind`` is ``stats``, ``formula`` or
    ``combine``.
    """

    name: str
    kind: str
    count: int
    top: tuple[tuple[int, float], ...]


@dataclass(frozen=True, slots=True)
class ScoringResult:
    """Everything the engine produces for one run.

    ``scores`` is ordered best first. ``weights`` are the normalized weights
    (they sum to 1). ``excluded`` lists teams left out for missing values.
    ``warnings`` holds every warning as text; ``stat_warnings`` holds the stat
    checks (family, cancel, correlation, coverage) with the stats they name.
    """

    scores: tuple[TeamScore, ...]
    weights: Mapping[str, float]
    excluded: tuple[int, ...] = ()
    warnings: tuple[str, ...] = ()
    stat_warnings: tuple[StatWarning, ...] = ()
    # Multi-step rankings only: every stage's best teams, in stage order.
    stages: tuple[StageSummary, ...] = ()


def normalize_weights(components: Sequence[ScoringComponent]) -> dict[str, float]:
    """Return each component's weight divided by the total, keyed by stat key.

    Raises ``InvalidScoringInputError`` for no components, duplicate keys, or a
    weight that is not a positive finite number.
    """
    if not components:
        raise InvalidScoringInputError("A ranking needs at least one component.")
    if all(float(component.weight) == 0 for component in components):
        raise InvalidScoringInputError(
            "The weights add up to 0. Give at least one stat a weight above 0."
        )
    raw: dict[str, float] = {}
    for component in components:
        if component.key in raw:
            raise InvalidScoringInputError(
                f"{component.key!r} is in this ranking twice. Remove one."
            )
        weight = float(component.weight)
        if not math.isfinite(weight) or weight <= 0:
            raise InvalidScoringInputError(
                f"Weight for {component.key!r} must be positive, got {weight}."
            )
        raw[component.key] = weight
    total = math.fsum(raw.values())
    return {key: weight / total for key, weight in raw.items()}


def zscores(values: Mapping[int, float]) -> dict[int, float] | None:
    """Return z-scores using the population standard deviation.

    Returns ``None`` when the values have no spread (or there are none), since
    a z-score is undefined there.
    """
    if not values:
        return None
    n = len(values)
    mean = math.fsum(values.values()) / n
    variance = math.fsum((v - mean) ** 2 for v in values.values()) / n
    std = math.sqrt(variance)
    scale = max(abs(v) for v in values.values())
    if std <= ZERO_SPREAD_RELATIVE * scale or std == 0:
        return None
    return {team: (v - mean) / std for team, v in values.items()}


def percentile_ranks(values: Mapping[int, float]) -> dict[int, float]:
    """Return percentile ranks from 0 (lowest) to 100 (highest).

    Tied values share the average of the ranks they span. A single value, or
    values that are all equal, sit at 50.
    """
    n = len(values)
    if n == 0:
        return {}
    if n == 1:
        return dict.fromkeys(values, PERCENTILE_MIDPOINT)
    ordered = sorted(values.items(), key=lambda item: item[1])
    result: dict[int, float] = {}
    start = 0
    while start < n:
        end = start
        while end + 1 < n and ordered[end + 1][1] == ordered[start][1]:
            end += 1
        # Ranks are 1-based, so the group spans start + 1 .. end + 1.
        average_rank = (start + end) / 2 + 1
        percentile = (average_rank - 1) / (n - 1) * 100
        for index in range(start, end + 1):
            result[ordered[index][0]] = percentile
        start = end + 1
    return result


def _validate(
    matrix: Mapping[int, Mapping[str, float | None]], options: ScoringOptions
) -> None:
    """Reject values the maths cannot handle, rather than ranking garbage."""
    if not 0 <= options.max_missing_share <= 1:
        raise InvalidScoringInputError("max_missing_share must be between 0 and 1.")
    if not 0 < options.correlation_threshold <= 1:
        raise InvalidScoringInputError("correlation_threshold must be in (0, 1].")
    if not 0 <= options.min_coverage <= 1:
        raise InvalidScoringInputError("min_coverage must be between 0 and 1.")
    for team_id, row in matrix.items():
        for key, value in row.items():
            if value is not None and not math.isfinite(value):
                raise InvalidScoringInputError(
                    f"Team {team_id} has a non-finite value for {key!r}."
                )


def _kept_teams(
    matrix: Mapping[int, Mapping[str, float | None]],
    keys: Sequence[str],
    options: ScoringOptions,
) -> tuple[list[int], list[int]]:
    """Split teams into (kept, excluded) by the missing-value policy."""
    kept: list[int] = []
    excluded: list[int] = []
    for team_id in sorted(matrix):
        row = matrix[team_id]
        missing = sum(1 for key in keys if row.get(key) is None)
        if missing == len(keys):
            drop = True  # nothing to score on, whatever the policy
        elif options.missing_policy == MissingPolicy.EXCLUDE:
            drop = missing / len(keys) > options.max_missing_share
        else:
            drop = False
        (excluded if drop else kept).append(team_id)
    return kept, excluded


def _normalize_stat(
    component: ScoringComponent,
    observed: Mapping[int, float],
    options: ScoringOptions,
    warnings: list[str],
) -> dict[int, float]:
    """Normalize one stat's observed values so that higher is always better."""
    if options.normalization == Normalization.ZSCORE:
        scaled = zscores(observed)
        if scaled is None:
            message = f"Stat {component.key!r} has no spread; it contributes 0."
            logger.warning(message)
            warnings.append(message)
            return dict.fromkeys(observed, Z_MIDPOINT)
        if not component.higher_is_better:
            scaled = {team: -z for team, z in scaled.items()}
        return scaled
    percentiles = percentile_ranks(observed)
    if len(set(observed.values())) <= 1:
        message = f"Stat {component.key!r} has no spread; it scores everyone at 50."
        logger.warning(message)
        warnings.append(message)
    if not component.higher_is_better:
        percentiles = {team: 100 - p for team, p in percentiles.items()}
    return percentiles


def rank_composites(composites: Mapping[int, float]) -> dict[int, int]:
    """Return competition ranks (1, 2, 2, 4), best composite first."""
    ordered = sorted(composites.items(), key=lambda item: (-item[1], item[0]))
    ranks: dict[int, int] = {}
    previous: float | None = None
    rank = 0
    for position, (team_id, composite) in enumerate(ordered, start=1):
        if previous is None or not math.isclose(
            composite, previous, rel_tol=0.0, abs_tol=TIE_TOLERANCE
        ):
            rank = position
            previous = composite
        ranks[team_id] = rank
    return ranks


def score_teams(
    matrix: Mapping[int, Mapping[str, float | None]],
    components: Sequence[ScoringComponent],
    options: ScoringOptions | None = None,
    stat_info: Mapping[str, StatInfo] | None = None,
) -> ScoringResult:
    """Score and rank every team in ``matrix``.

    ``matrix`` maps team id to ``{stat key: value}``. A missing key and a
    ``None`` both mean the team has no value for that stat. ``stat_info`` adds
    labels and families so the stat checks can name stats and spot families;
    without it the checks still run on polarity, correlation and coverage.
    """
    options = options or ScoringOptions()
    weights = normalize_weights(components)
    _validate(matrix, options)
    keys = [component.key for component in components]
    kept, excluded = _kept_teams(matrix, keys, options)
    warnings: list[str] = []
    infos = [
        StatInfo(
            key=component.key,
            higher_is_better=component.higher_is_better,
            label=info.label if (info := (stat_info or {}).get(component.key)) else "",
            family=info.family if info else "",
        )
        for component in components
    ]
    stat_warnings = check_stats(
        matrix,
        infos,
        correlation_threshold=options.correlation_threshold,
        min_coverage=options.min_coverage,
    )
    warnings.extend(warning.message for warning in stat_warnings)

    normalized: dict[str, dict[int, float]] = {}
    fill: dict[str, float] = {}
    midpoint = (
        Z_MIDPOINT
        if options.normalization == Normalization.ZSCORE
        else PERCENTILE_MIDPOINT
    )
    for component in components:
        observed = {
            team: float(value)
            for team in kept
            if (value := matrix[team].get(component.key)) is not None
        }
        scaled = _normalize_stat(component, observed, options, warnings)
        normalized[component.key] = scaled
        # "Worst" is the lowest normalized value, after polarity is applied.
        if options.missing_policy == MissingPolicy.WORST and scaled:
            fill[component.key] = min(scaled.values())
        else:
            fill[component.key] = midpoint

    contributions: dict[int, dict[str, float]] = {}
    imputed: dict[int, list[str]] = {}
    for team in kept:
        row: dict[str, float] = {}
        for key in keys:
            value = normalized[key].get(team)
            if value is None:
                value = fill[key]
                imputed.setdefault(team, []).append(key)
            row[key] = weights[key] * value
        contributions[team] = row

    composites = {team: math.fsum(row.values()) for team, row in contributions.items()}
    ranks = rank_composites(composites)
    scores = sorted(
        (
            TeamScore(
                team_id=team,
                composite=composites[team],
                rank=ranks[team],
                contributions=contributions[team],
                imputed=tuple(imputed.get(team, ())),
            )
            for team in kept
        ),
        key=lambda score: (score.rank, score.team_id),
    )
    return ScoringResult(
        scores=tuple(scores),
        weights=weights,
        excluded=tuple(excluded),
        warnings=tuple(warnings),
        stat_warnings=stat_warnings,
    )
