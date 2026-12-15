"""The model scorecard: tiles, baseline comparisons and calibration (E10-01).

Counts come from ``ModelSeasonSummary`` (E9-05), so a page costs a handful of
queries however many games were graded. Calibration averages and the close-game
Vegas comparison are not on the summaries, so one aggregate over ``GradeResult``
supplies them. Nothing here reads a line or poll from after lock time: the
baseline fields on a result were copied onto the pick when it locked.
"""

import logging
from dataclasses import dataclass
from typing import Any

from django.db.models import Avg, Count, Q, Sum

from predictions.models import GradeResult, ModelSeasonSummary, PredictiveModel
from predictions.services.rating_baselines import BASELINE_KEYS, baseline_label

logger = logging.getLogger(__name__)

ALL_SEASONS = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class Comparison:
    """The model against one baseline on the games the baseline called.

    ``n`` is the matched subset. Both sides are scored on it, so the difference
    is like for like. Rates are None when the subset is empty.
    """

    label: str
    n: int
    model_correct: int
    baseline_correct: int

    @property
    def model_rate(self) -> float | None:
        """Return the model's share right on the matched subset."""
        return self.model_correct / self.n if self.n else None

    @property
    def baseline_rate(self) -> float | None:
        """Return the baseline's share right on the matched subset."""
        return self.baseline_correct / self.n if self.n else None

    @property
    def difference(self) -> float | None:
        """Return model minus baseline, in rate (0.05 is five points)."""
        if not self.n:
            return None
        return (self.model_correct - self.baseline_correct) / self.n


@dataclass(frozen=True, slots=True, kw_only=True)
class Metric:
    """A calibration metric averaged over ``n`` graded games (None when n is 0)."""

    label: str
    value: float | None
    n: int
    hint: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Scorecard:
    """Everything the scorecard tiles show for one model and season choice."""

    season: str
    seasons: tuple[int, ...]
    graded: int
    su_correct: int
    excluded: int
    close_graded: int
    close_su_correct: int
    su_baselines: tuple[Comparison, ...]
    rating_baselines: tuple[Comparison, ...]
    close_baseline: Comparison
    disagreement: Comparison
    metrics: tuple[Metric, ...]

    @property
    def close_baselines(self) -> tuple[Comparison, ...]:
        """Return the close-game comparison as a one-item tuple for the template."""
        return (self.close_baseline,)

    @property
    def disagreement_list(self) -> tuple[Comparison, ...]:
        """Return the disagreement comparison as a one-item tuple."""
        return (self.disagreement,)

    @property
    def su_rate(self) -> float | None:
        """Return the straight-up rate, or None with nothing graded."""
        return self.su_correct / self.graded if self.graded else None

    @property
    def close_rate(self) -> float | None:
        """Return the close-game straight-up rate, or None with none graded."""
        return self.close_su_correct / self.close_graded if self.close_graded else None


def _sums(model: PredictiveModel, season: str) -> dict[str, int]:
    """Return the summed summary counts for the season (or all seasons)."""
    rows = ModelSeasonSummary.objects.filter(model=model)
    if season != ALL_SEASONS:
        rows = rows.filter(season_id=int(season))
    fields = (
        "graded",
        "su_correct",
        "excluded",
        "close_graded",
        "close_su_correct",
        "vegas_games",
        "vegas_model_correct",
        "vegas_baseline_correct",
        "ap_games",
        "ap_model_correct",
        "ap_baseline_correct",
        "cfp_games",
        "cfp_model_correct",
        "cfp_baseline_correct",
        "vegas_disagree_games",
        "vegas_disagree_model_won",
    )
    totals = rows.aggregate(**{name: Sum(name) for name in fields})
    return {name: totals[name] or 0 for name in fields}


def _result_aggregate(model: PredictiveModel, season: str) -> dict[str, Any]:
    """Return calibration averages and the close-game Vegas subset in one query."""
    graded = GradeResult.objects.filter(model=model, exclusion_reason="")
    if season != ALL_SEASONS:
        graded = graded.filter(game__season_id=int(season))
    close_vegas = Q(close_game=True, vegas_favorite_won__isnull=False)
    return graded.aggregate(
        avg_brier=Avg("brier"),
        n_brier=Count("brier"),
        avg_log_loss=Avg("log_loss"),
        n_log_loss=Count("log_loss"),
        mae=Avg("abs_margin_error"),
        n_mae=Count("abs_margin_error"),
        close_vegas_n=Count("pk", filter=close_vegas),
        close_vegas_model=Count("pk", filter=close_vegas & Q(su_correct=True)),
        close_vegas_baseline=Count(
            "pk", filter=close_vegas & Q(vegas_favorite_won=True)
        ),
        **_rating_aggregates(),
    )


def _rating_aggregates() -> dict[str, Any]:
    """Return aggregate expressions counting each rating or BCS-style baseline.

    The calls live in a JSON field on each result, not in the summary counts.
    Counting them with the calibration aggregate keeps the page's query count
    the same. Per key: games it called, games the model got right among them,
    and games the baseline got right.
    """
    aggregates: dict[str, Any] = {}
    for key in BASELINE_KEYS:
        called = Q(baseline_won__has_key=key)
        aggregates[f"{key}_n"] = Count("pk", filter=called)
        aggregates[f"{key}_model"] = Count("pk", filter=called & Q(su_correct=True))
        aggregates[f"{key}_base"] = Count(
            "pk", filter=Q(**{f"baseline_won__{key}": True})
        )
    return aggregates


def _rating_comparisons(agg: dict[str, Any]) -> tuple[Comparison, ...]:
    """Return a comparison for each baseline that called a graded game."""
    return tuple(
        Comparison(
            label=baseline_label(key),
            n=int(agg[f"{key}_n"]),
            model_correct=int(agg[f"{key}_model"]),
            baseline_correct=int(agg[f"{key}_base"]),
        )
        for key in BASELINE_KEYS
        if agg[f"{key}_n"]
    )


def _opt(value: float | None) -> float | None:
    """Return ``value`` as a float, keeping None (an average over no rows)."""
    return None if value is None else float(value)


def season_options(model: PredictiveModel) -> tuple[int, ...]:
    """Return the seasons this model has results for, newest first."""
    rows = (
        ModelSeasonSummary.objects.filter(model=model)
        .order_by("-season_id")
        .values_list("season_id", flat=True)
    )
    return tuple(int(year) for year in rows)


def build_scorecard(model: PredictiveModel, season: str = ALL_SEASONS) -> Scorecard:
    """Return the scorecard for ``model``; an unknown ``season`` means all."""
    seasons = season_options(model)
    if season != ALL_SEASONS and not (season.isdigit() and int(season) in seasons):
        season = ALL_SEASONS
    sums = _sums(model, season)
    agg = _result_aggregate(model, season)
    baselines = tuple(
        Comparison(
            label=label,
            n=sums[f"{key}_games"],
            model_correct=sums[f"{key}_model_correct"],
            baseline_correct=sums[f"{key}_baseline_correct"],
        )
        for key, label in (("vegas", "Vegas"), ("ap", "AP poll"), ("cfp", "CFP poll"))
    )
    won = sums["vegas_disagree_model_won"]
    lost = sums["vegas_disagree_games"] - won
    metrics = (
        Metric(
            label="Brier score",
            value=_opt(agg["avg_brier"]),
            n=int(agg["n_brier"]),
            hint="Lower is better. 0.25 is a coin flip.",
        ),
        Metric(
            label="Log loss",
            value=_opt(agg["avg_log_loss"]),
            n=int(agg["n_log_loss"]),
            hint="Lower is better. 0.69 is a coin flip.",
        ),
        Metric(
            label="Margin error",
            value=_opt(agg["mae"]),
            n=int(agg["n_mae"]),
            hint="Mean absolute error in points. Lower is better.",
        ),
    )
    logger.debug("Scorecard for model %s season %r", model.pk, season)
    return Scorecard(
        season=season,
        seasons=seasons,
        graded=sums["graded"],
        su_correct=sums["su_correct"],
        excluded=sums["excluded"],
        close_graded=sums["close_graded"],
        close_su_correct=sums["close_su_correct"],
        su_baselines=baselines,
        rating_baselines=_rating_comparisons(agg),
        close_baseline=Comparison(
            label="Vegas",
            n=int(agg["close_vegas_n"]),
            model_correct=int(agg["close_vegas_model"]),
            baseline_correct=int(agg["close_vegas_baseline"]),
        ),
        disagreement=Comparison(
            label="Vegas", n=won + lost, model_correct=won, baseline_correct=lost
        ),
        metrics=metrics,
    )
