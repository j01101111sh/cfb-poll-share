"""Cumulative weekly straight-up accuracy for the model page chart (E10-02).

The numbers are running sums of ``ModelWeekSummary`` rows, so a re-graded week
changes every later point the same way it changes the season total. Each
baseline is scored on its matched subset (only the games it called). The model
line covers every graded game; the table also shows the model on each matched
subset so a gap on the chart can be checked like for like.
"""

import logging
from dataclasses import dataclass

from core.services.tables import Column, Table, build_table
from predictions.models import ModelWeekSummary, PredictiveModel
from stats.models import SeasonType

logger = logging.getLogger(__name__)

ALL_SEASONS = ""
DASH = "\N{EN DASH}"
SERIES_LABELS = ("Model", "Vegas favorite", "AP poll favorite")

# Regular-season weeks come before the postseason in a season.
_TYPE_ORDER = {SeasonType.REGULAR.value: 0, SeasonType.POSTSEASON.value: 1}

_COUNTS = (
    "graded",
    "su_correct",
    "vegas_games",
    "vegas_model_correct",
    "vegas_baseline_correct",
    "ap_games",
    "ap_model_correct",
    "ap_baseline_correct",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AccuracyTrend:
    """The chart payload and the accessible table with the same numbers."""

    labels: tuple[str, ...]
    lines: dict[str, tuple[float | None, ...]]
    table: Table

    @property
    def weeks(self) -> int:
        """Return how many weeks have a point."""
        return len(self.labels)

    @property
    def chart(self) -> dict[str, object]:
        """Return the JSON the chart script reads (labels and one series per line)."""
        return {
            "labels": list(self.labels),
            "series": [
                {"label": name, "data": list(data)} for name, data in self.lines.items()
            ],
        }


def _rate(correct: int, games: int) -> float | None:
    """Return ``correct`` over ``games`` as a percentage, or None with no games."""
    return round(100 * correct / games, 1) if games else None


def _text(value: float | None) -> str:
    """Format a percentage for the table, or a dash when there is none."""
    return DASH if value is None else f"{value:.1f}%"


def _label(season: int, season_type: str, week: int, *, with_season: bool) -> str:
    """Return the point label, such as ``Wk 3``, ``2025 Wk 3`` or ``Post 1``."""
    name = "Post" if season_type == SeasonType.POSTSEASON.value else "Wk"
    base = f"{name} {week}"
    return f"{season} {base}" if with_season else base


def build_accuracy_trend(
    model: PredictiveModel, season: str = ALL_SEASONS
) -> AccuracyTrend:
    """Return the cumulative accuracy trend; an empty season string means all.

    The caller passes a season it has already validated (the scorecard does).
    Weeks with nothing graded are skipped, so every point has a model rate.
    """
    rows = ModelWeekSummary.objects.filter(model=model, graded__gt=0)
    if season != ALL_SEASONS:
        rows = rows.filter(season_id=int(season))
    ordered = sorted(
        rows,
        key=lambda r: (r.season_id, _TYPE_ORDER.get(r.season_type, 0), r.week),
    )
    totals = dict.fromkeys(_COUNTS, 0)
    labels: list[str] = []
    series: tuple[list[float | None], ...] = ([], [], [])
    table_rows: list[list[object]] = []
    for row in ordered:
        for name in _COUNTS:
            totals[name] += getattr(row, name)
        label = _label(
            row.season_id,
            row.season_type,
            row.week,
            with_season=season == ALL_SEASONS,
        )
        model_rate = _rate(totals["su_correct"], totals["graded"])
        vegas_rate = _rate(totals["vegas_baseline_correct"], totals["vegas_games"])
        ap_rate = _rate(totals["ap_baseline_correct"], totals["ap_games"])
        model_on_vegas = _rate(totals["vegas_model_correct"], totals["vegas_games"])
        model_on_ap = _rate(totals["ap_model_correct"], totals["ap_games"])
        labels.append(label)
        for line, value in zip(series, (model_rate, vegas_rate, ap_rate), strict=True):
            line.append(value)
        table_rows.append(
            [
                label,
                f"{totals['graded']}",
                _text(model_rate),
                _text(vegas_rate),
                _text(model_on_vegas),
                _text(ap_rate),
                _text(model_on_ap),
            ]
        )
    table = build_table(
        caption="Cumulative straight-up accuracy through each week",
        columns=[
            Column(label="Through", frozen=True),
            Column(label="Games", numeric=True),
            Column(label="Model", numeric=True),
            Column(label="Vegas favorite", numeric=True),
            Column(label="Model on Vegas games", numeric=True, secondary=True),
            Column(label="AP poll favorite", numeric=True),
            Column(label="Model on AP games", numeric=True, secondary=True),
        ],
        rows=table_rows,
        empty_title="No graded weeks yet",
        table_id="accuracy-trend",
    )
    logger.debug("Accuracy trend for model %s: %s weeks", model.pk, len(labels))
    return AccuracyTrend(
        labels=tuple(labels),
        lines={
            name: tuple(data) for name, data in zip(SERIES_LABELS, series, strict=True)
        },
        table=table,
    )
