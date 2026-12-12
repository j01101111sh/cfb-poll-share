"""Grade a simulation against how the games finished (#521).

This is the *grading* half. It takes the finished ``SimulationEstimates`` and
joins final scores, the Vegas line and the poll-implied side onto them. It
cannot change an estimate. Nothing is written: no ``Pick``, ``GradedScore`` or
model summary, so a simulation never counts toward a model's record.

The Vegas line is the consensus line as it stood at kickoff and the poll side
comes from the latest AP poll known before kickoff. Both are shown for
comparison only; neither feeds an estimate.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from predictions.services.baselines import Baseline, baseline_pick
from predictions.services.metrics import (
    GradedPick,
    MetricResult,
    brier_score,
    log_loss,
    margin_mae,
    straight_up_accuracy,
)
from predictions.services.simulation_estimates import SimulatedGame, SimulationEstimates
from stats.models import Game
from stats.services.betting_lines import consensus_line

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SimulationRow:
    """One game: the estimate next to what happened.

    ``final_margin`` is home minus away and None until the game is final.
    ``spread_error`` is ``final_margin - estimated margin`` (positive means home
    did better than the model said). ``vegas_spread`` is home-side, negative
    when the home team is favored.
    """

    game: SimulatedGame
    final_home: int | None
    final_away: int | None
    pick_home: bool | None
    correct: bool | None
    spread_error: float | None
    vegas_spread: float | None
    vegas_pick_home: bool | None
    poll_pick_home: bool | None

    @property
    def final_margin(self) -> int | None:
        """Return home minus away, or None if the game has no final score."""
        if self.final_home is None or self.final_away is None:
            return None
        return self.final_home - self.final_away


@dataclass(frozen=True, slots=True)
class SimulationReport:
    """Rows and summary for one simulation."""

    estimates: SimulationEstimates
    rows: tuple[SimulationRow, ...]
    straight_up: MetricResult
    brier: MetricResult
    log_loss: MetricResult
    margin_mae: MetricResult
    vegas_straight_up: MetricResult
    poll_straight_up: MetricResult
    pending: int
    unrated: int


def _final_scores(game_ids: list[int]) -> dict[int, tuple[int, int]]:
    """Return ``{game id: (home, away)}`` for finished, scored, non-cancelled games."""
    rows = Game.objects.filter(
        pk__in=game_ids,
        completed=True,
        cancelled=False,
        home_points__isnull=False,
        away_points__isnull=False,
    ).values_list("pk", "home_points", "away_points")
    return {
        pk: (home, away)
        for pk, home, away in rows
        if home is not None and away is not None
    }


def _vegas(game: Game, kickoff: datetime) -> tuple[float | None, bool | None]:
    """Return the kickoff consensus spread and the favorite's side (True = home)."""
    line = consensus_line(game, kickoff)
    spread = (
        float(line.spread) if line is not None and line.spread is not None else None
    )
    return spread, baseline_pick(Baseline.VEGAS, game, kickoff)


def grade_simulation(estimates: SimulationEstimates) -> SimulationReport:
    """Join finals, Vegas and the AP poll onto ``estimates`` and summarize."""
    ids = [g.game_id for g in estimates.games]
    finals = _final_scores(ids)
    games = Game.objects.in_bulk(ids)
    rows: list[SimulationRow] = []
    graded: list[GradedPick] = []
    vegas: list[GradedPick] = []
    poll: list[GradedPick] = []
    pending = unrated = 0
    for sim in estimates.games:
        estimate = sim.estimate
        score = finals.get(sim.game_id)
        game = games[sim.game_id]
        spread, vegas_home = _vegas(game, sim.kickoff)
        poll_home = baseline_pick(Baseline.AP, game, sim.kickoff)
        pick_home = estimate.margin >= 0 if estimate is not None else None
        correct: bool | None = None
        error: float | None = None
        if estimate is None:
            unrated += 1
        if score is None:
            pending += 1
        elif score[0] != score[1]:
            actual = float(score[0] - score[1])
            if estimate is not None:
                pick = GradedPick(
                    pick_home=estimate.margin >= 0,
                    actual_home_margin=actual,
                    home_win_probability=estimate.home_win_probability,
                    predicted_margin=estimate.margin,
                )
                graded.append(pick)
                correct = pick.correct
                error = actual - estimate.margin
            for side, bucket in ((vegas_home, vegas), (poll_home, poll)):
                if side is not None:
                    bucket.append(GradedPick(pick_home=side, actual_home_margin=actual))
        rows.append(
            SimulationRow(
                game=sim,
                final_home=score[0] if score else None,
                final_away=score[1] if score else None,
                pick_home=pick_home,
                correct=correct,
                spread_error=error,
                vegas_spread=spread,
                vegas_pick_home=vegas_home,
                poll_pick_home=poll_home,
            )
        )
    return SimulationReport(
        estimates=estimates,
        rows=tuple(rows),
        straight_up=straight_up_accuracy(graded),
        brier=brier_score(graded),
        log_loss=log_loss(graded),
        margin_mae=margin_mae(graded),
        vegas_straight_up=straight_up_accuracy(vegas),
        poll_straight_up=straight_up_accuracy(poll),
        pending=pending,
        unrated=unrated,
    )
