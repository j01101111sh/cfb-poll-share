"""Against-the-spread record, calibration buckets and best/worst calls (#490).

Everything is built from values copied onto the pick when it locked (the line,
the margin and the win probability) and the final margin on the grade result,
so nothing here reads data from after kickoff. The pure math is in
:mod:`predictions.services.metrics`; this module fetches rows and shapes them
for the scorecard. Picks without a lock-time spread are left out of the ATS
record, as they are from the close-game metric.
"""

import logging
from dataclasses import dataclass

from django.db.models import F, QuerySet
from django.db.models.functions import Abs
from django.utils.html import format_html

from core.services.tables import Column, Table, build_table
from predictions.models import GradeResult, PredictiveModel
from predictions.services.metrics import (
    ATS_EDGE_THRESHOLDS,
    AtsRecord,
    CalibrationBucket,
    GradedPick,
    ats_record,
    calibration_buckets,
)
from stats.models import Game
from stats.services.game_links import game_link

logger = logging.getLogger(__name__)

ALL_SEASONS = ""
DASH = "\N{EN DASH}"
CALL_LIMIT = 5

CALL_COLUMNS = (
    Column(label="Game", frozen=True),
    Column(label="Pick"),
    Column(label="Line"),
    Column(label="Model chance", numeric=True),
    Column(label="Final"),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AtsLine:
    """One row of the ATS tile: a record at an edge filter."""

    label: str
    record: AtsRecord

    @property
    def text(self) -> str:
        """Return ``W-L`` with pushes added only when there are some."""
        base = f"{self.record.wins}\N{EN DASH}{self.record.losses}"
        if self.record.pushes:
            return f"{base}\N{EN DASH}{self.record.pushes}"
        return base

    @property
    def rate(self) -> float | None:
        """Return the win rate over decided games, or None."""
        return self.record.win_rate


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadCalibration:
    """The ATS lines, the reliability data and the two call tables."""

    ats: tuple[AtsLine, ...]
    buckets: tuple[CalibrationBucket, ...]
    calibration_table: Table
    upsets: Table
    misses: Table

    @property
    def has_ats(self) -> bool:
        """Return True when any game has an ATS call."""
        return self.ats[0].record.n > 0

    @property
    def has_calibration(self) -> bool:
        """Return True when any pick has a win probability."""
        return any(b.n for b in self.buckets)

    @property
    def chart(self) -> dict[str, object]:
        """Return the JSON the chart script reads (percent values, gaps as null)."""
        return {
            "labels": [_bucket_label(b) for b in self.buckets],
            "series": [
                {
                    "label": "Average predicted home win chance",
                    "data": [_pct(b.mean_predicted) for b in self.buckets],
                },
                {
                    "label": "Home team actually won",
                    "data": [_pct(b.actual_rate) for b in self.buckets],
                },
            ],
        }


def _pct(value: float | None) -> float | None:
    """Return a 0 to 1 rate as a percentage with one decimal, keeping None."""
    return None if value is None else round(100 * value, 1)


def _text(value: float | None) -> str:
    """Format a 0 to 1 rate for a table, or a dash."""
    return DASH if value is None else f"{100 * value:.1f}%"


def _bucket_label(bucket: CalibrationBucket) -> str:
    """Return a label such as ``40 to 50% (12)`` with the game count."""
    return (
        f"{round(100 * bucket.low)}\N{EN DASH}{round(100 * bucket.high)}% ({bucket.n})"
    )


def _graded(model: PredictiveModel, season: str) -> QuerySet[GradeResult]:
    """Return the model's graded results, narrowed to a season when given."""
    queryset = GradeResult.objects.filter(model=model, exclusion_reason="")
    if season != ALL_SEASONS:
        queryset = queryset.filter(game__season_id=int(season))
    return queryset


def _graded_picks(model: PredictiveModel, season: str) -> list[GradedPick]:
    """Return one ``GradedPick`` per graded result, in a single query."""
    rows = _graded(model, season).values_list(
        "actual_margin",
        "pick__pick_home",
        "pick__margin",
        "pick__home_win_probability",
        "pick__line_spread",
    )
    picks: list[GradedPick] = []
    for actual, pick_home, margin, probability, spread in rows:
        if actual is None or actual == 0 or pick_home is None:
            continue  # cannot be graded; the grader never writes such a row
        picks.append(
            GradedPick(
                pick_home=pick_home,
                actual_home_margin=float(actual),
                home_win_probability=probability,
                predicted_margin=margin,
                spread=None if spread is None else float(spread),
            )
        )
    return picks


def _school(game: Game, home: bool) -> str:
    """Return the school name of a game's home or away team."""
    side = game.home_team_season if home else game.away_team_season
    return side.team.school


def _call_row(result: GradeResult) -> tuple[object, ...]:
    """Return one table row for a call: game, pick, line, chance and final."""
    game, pick = result.game, result.pick
    if pick is None or pick.pick_home is None:
        raise ValueError("a graded result always has a pick")
    joiner = "vs" if game.neutral_site else "at"
    spread = pick.line_spread
    if spread is None or spread == 0:
        line = "Pick'em" if spread == 0 else "No line"
    else:
        line = f"{_school(game, spread < 0)} -{abs(spread).normalize():f}"
    home_chance = pick.home_win_probability
    chance = (
        None
        if home_chance is None
        else home_chance
        if pick.pick_home
        else 1.0 - home_chance
    )
    return (
        format_html(
            "{} W{}: {}",
            game.season_id,
            game.week,
            game_link(
                game.pk, f"{_school(game, False)} {joiner} {_school(game, True)}"
            ),
        ),
        _school(game, pick.pick_home),
        line,
        _text(chance),
        f"{_school(game, True)} {result.home_points}, "
        f"{_school(game, False)} {result.away_points}",
    )


def _calls(queryset: QuerySet[GradeResult]) -> list[GradeResult]:
    """Return the first few results with the objects the rows read."""
    return list(
        queryset.select_related(
            "pick", "game__home_team_season__team", "game__away_team_season__team"
        )[:CALL_LIMIT]
    )


def _best_upsets(model: PredictiveModel, season: str) -> list[GradeResult]:
    """Return correct picks against the Vegas favorite, biggest underdog first."""
    return _calls(
        _graded(model, season)
        .filter(
            su_correct=True, agreed_with_vegas=False, pick__line_spread__isnull=False
        )
        .order_by(Abs("pick__line_spread").desc(), "game_id")
    )


def _biggest_misses(model: PredictiveModel, season: str) -> list[GradeResult]:
    """Return wrong picks the model was surest of, most confident first."""
    return _calls(
        _graded(model, season)
        .filter(su_correct=False, pick__home_win_probability__isnull=False)
        .order_by(Abs(F("pick__home_win_probability") - 0.5).desc(), "game_id")
    )


def build_spread_calibration(
    model: PredictiveModel, season: str = ALL_SEASONS
) -> SpreadCalibration:
    """Return ATS, calibration and call tables; the caller validates ``season``."""
    picks = _graded_picks(model, season)
    ats = (
        AtsLine(label="All picks with a line", record=ats_record(picks)),
        *(
            AtsLine(
                label=f"Edge of {edge:g}+ points",
                record=ats_record(picks, min_edge=edge),
            )
            for edge in ATS_EDGE_THRESHOLDS
        ),
    )
    buckets = calibration_buckets(picks)
    calibration_table = build_table(
        caption="Predicted home win chance against how often home won",
        columns=[
            Column(label="Predicted chance", frozen=True),
            Column(label="Games", numeric=True),
            Column(label="Average predicted", numeric=True),
            Column(label="Home won", numeric=True),
        ],
        rows=[
            [
                f"{round(100 * b.low)}\N{EN DASH}{round(100 * b.high)}%",
                f"{b.n}",
                _text(b.mean_predicted),
                _text(b.actual_rate),
            ]
            for b in buckets
            if b.n
        ],
        empty_title="No picks with a win chance yet",
        table_id="calibration",
    )
    logger.debug("Spread and calibration for model %s season %r", model.pk, season)
    return SpreadCalibration(
        ats=ats,
        buckets=buckets,
        calibration_table=calibration_table,
        upsets=build_table(
            caption="Best upset calls: correct picks against the Vegas favorite",
            columns=CALL_COLUMNS,
            rows=[_call_row(r) for r in _best_upsets(model, season)],
            empty_title="No upset calls yet",
            empty_message="Correct picks against the Vegas favorite appear here.",
            table_id="best-upsets",
        ),
        misses=build_table(
            caption="Biggest misses: wrong picks the model was surest of",
            columns=CALL_COLUMNS,
            rows=[_call_row(r) for r in _biggest_misses(model, season)],
            empty_title="No misses yet",
            empty_message="Wrong picks appear here, most confident first.",
            table_id="biggest-misses",
        ),
    )
