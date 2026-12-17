"""Compare two predictive models, usually two versions of one model (#600).

Two versions start tracking at different times, so their raw scorecards are not
like for like. The comparison therefore also scores both on the **matched
subset**: games both graded (neither excluded), the same idea as the baseline
grading in docs/baseline-grading.md. It reads stored grades and the recipe
snapshots only: no CFBD calls, and nothing is recomputed from newer data.
"""

import json
import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from predictions.models import GradeResult, PredictiveModel
from predictions.services.scorecard import (
    Comparison,
    Metric,
    Scorecard,
    build_scorecard,
)

logger = logging.getLogger(__name__)

# Longest option value shown before it is cut (formulas and rule lists).
MAX_VALUE_LENGTH = 120


@dataclass(frozen=True, slots=True, kw_only=True)
class MatchedSubset:
    """Both models on the games both graded.

    Rates and averages are None when there are no matched games (or, for the
    Vegas rows, no matched game with a Vegas call that both copied alike).
    """

    games: int
    a_correct: int
    b_correct: int
    disagreements: int
    a_won_disagreements: int
    a_brier: float | None
    b_brier: float | None
    a_margin_error: float | None
    b_margin_error: float | None
    vegas_games: int
    a_vegas_correct: int
    b_vegas_correct: int
    vegas_correct: int

    @property
    def b_won_disagreements(self) -> int:
        """Return how many disagreements B got right."""
        return self.disagreements - self.a_won_disagreements

    @property
    def a_rate(self) -> float | None:
        """Return A's straight-up rate on the matched games."""
        return self.a_correct / self.games if self.games else None

    @property
    def b_rate(self) -> float | None:
        """Return B's straight-up rate on the matched games."""
        return self.b_correct / self.games if self.games else None


@dataclass(frozen=True, slots=True)
class ComponentChange:
    """A stat that was added, removed or re-weighted between two recipes."""

    stat: str
    kind: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class OptionChange:
    """An option or parameter whose value differs."""

    label: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class RecipeDiff:
    """What differs between two models' frozen recipes."""

    components: tuple[ComponentChange, ...]
    options: tuple[OptionChange, ...]

    @property
    def identical(self) -> bool:
        """Return True when nothing differs."""
        return not self.components and not self.options


@dataclass(frozen=True, slots=True)
class VersionComparison:
    """Everything the comparison page shows."""

    a: PredictiveModel
    b: PredictiveModel
    season: str
    card_a: Scorecard
    card_b: Scorecard
    matched: MatchedSubset
    diff: RecipeDiff

    @property
    def baseline_rows(self) -> tuple[tuple[Comparison, Comparison], ...]:
        """Return each Vegas or poll comparison of A paired with B's."""
        return tuple(
            zip(self.card_a.su_baselines, self.card_b.su_baselines, strict=True)
        )

    @property
    def metric_rows(self) -> tuple[tuple[Metric, Metric], ...]:
        """Return each calibration metric of A paired with B's."""
        return tuple(zip(self.card_a.metrics, self.card_b.metrics, strict=True))


def _text(value: Any) -> str:  # noqa: ANN401  # snapshot values are any JSON
    """Return ``value`` as short display text; blank and None read as ``-``."""
    if value is None or value == "":
        return "-"
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return text if len(text) <= MAX_VALUE_LENGTH else text[: MAX_VALUE_LENGTH - 1] + "…"


def _components(snapshot: dict[str, Any]) -> dict[str, str]:
    """Return ``{stat key: weight text}`` of a snapshot's weighted stats."""
    return {
        str(row["stat"]): str(row["weight"])
        for row in snapshot.get("components", [])
        if isinstance(row, dict) and "stat" in row
    }


def recipe_diff(a: PredictiveModel, b: PredictiveModel) -> RecipeDiff:
    """Return how B's recipe differs from A's: stats, weights, options, parameters."""
    first, second = a.config_snapshot or {}, b.config_snapshot or {}
    before, after = _components(first), _components(second)
    changes: list[ComponentChange] = []
    for stat in sorted(before.keys() | after.keys()):
        if stat not in after:
            changes.append(ComponentChange(stat, "removed", before[stat], "-"))
        elif stat not in before:
            changes.append(ComponentChange(stat, "added", "-", after[stat]))
        elif before[stat] != after[stat]:
            changes.append(ComponentChange(stat, "weight", before[stat], after[stat]))
    options: list[OptionChange] = []
    skip = {"components", "v"}
    for key in sorted((first.keys() | second.keys()) - skip):
        if first.get(key) != second.get(key):
            options.append(
                OptionChange(
                    key.replace("_", " "), _text(first.get(key)), _text(second.get(key))
                )
            )
    for label, left, right in (
        ("home-field advantage", a.hfa_points, b.hfa_points),
        ("k", a.k, b.k),
        ("sigma", a.sigma, b.sigma),
    ):
        if left != right:
            options.append(OptionChange(label, f"{left:g}", f"{right:g}"))
    return RecipeDiff(tuple(changes), tuple(options))


def _mean(values: list[float]) -> float | None:
    """Return the average of ``values``, or None when empty."""
    return sum(values) / len(values) if values else None


def matched_subset(
    a: PredictiveModel, b: PredictiveModel, season: str = ""
) -> MatchedSubset:
    """Score both models on the games both graded, optionally in one season."""
    rows = GradeResult.objects.filter(model__in=[a, b], exclusion_reason="")
    if season.isdigit():
        rows = rows.filter(game__season_id=int(season))
    by_game: dict[
        int, dict[int, tuple[bool, float | None, float | None, bool | None]]
    ] = defaultdict(dict)
    for game_id, model_id, correct, brier, error, vegas in rows.values_list(
        "game_id",
        "model_id",
        "su_correct",
        "brier",
        "abs_margin_error",
        "vegas_favorite_won",
    ):
        by_game[game_id][model_id] = (bool(correct), brier, error, vegas)
    games = a_correct = b_correct = disagreements = a_won = 0
    vegas_games = a_vegas = b_vegas = vegas_right = 0
    a_brier: list[float] = []
    b_brier: list[float] = []
    a_error: list[float] = []
    b_error: list[float] = []
    for pair in by_game.values():
        if a.pk not in pair or b.pk not in pair:
            continue
        left, right = pair[a.pk], pair[b.pk]
        games += 1
        a_correct += left[0]
        b_correct += right[0]
        if left[0] != right[0]:
            disagreements += 1
            a_won += left[0]
        for source, target in ((left, a_brier), (right, b_brier)):
            if source[1] is not None:
                target.append(source[1])
        for source, target in ((left, a_error), (right, b_error)):
            if source[2] is not None:
                target.append(source[2])
        # Each copied the line at its own lock time; count only games where both
        # saw the same Vegas favorite win or lose, so the baseline is shared.
        if left[3] is not None and left[3] == right[3]:
            vegas_games += 1
            a_vegas += left[0]
            b_vegas += right[0]
            vegas_right += bool(left[3])
    return MatchedSubset(
        games=games,
        a_correct=a_correct,
        b_correct=b_correct,
        disagreements=disagreements,
        a_won_disagreements=a_won,
        a_brier=_mean(a_brier),
        b_brier=_mean(b_brier),
        a_margin_error=_mean(a_error),
        b_margin_error=_mean(b_error),
        vegas_games=vegas_games,
        a_vegas_correct=a_vegas,
        b_vegas_correct=b_vegas,
        vegas_correct=vegas_right,
    )


def compare_models(
    a: PredictiveModel, b: PredictiveModel, season: str = ""
) -> VersionComparison:
    """Return both scorecards, the matched-subset comparison and the recipe diff."""
    card_a = build_scorecard(a, season)
    card_b = build_scorecard(b, season)
    # An unknown season falls back to all seasons in each scorecard; keep the
    # matched subset on the same footing.
    chosen = card_a.season if card_a.season == card_b.season else ""
    logger.debug("Comparing models %s and %s (season %r)", a.pk, b.pk, chosen)
    return VersionComparison(
        a=a,
        b=b,
        season=chosen,
        card_a=card_a,
        card_b=card_b,
        matched=matched_subset(a, b, chosen),
        diff=recipe_diff(a, b),
    )
