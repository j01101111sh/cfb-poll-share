"""Evaluation metrics for graded picks (E9-03).

This module is pure (no ORM, no settings), so it is tested on plain numbers.
The grader (E9-02) and the baseline matcher (E9-04) build :class:`GradedPick`
values and call these functions.

Conventions (ADR 0006):

- Margins are **home score minus away score**; positive favors home.
- ``spread`` is the lock-time Vegas spread in the CFBD convention: home-side,
  negative means the home team is favored. A model margin is ``-spread``.
- Cancelled games and games with equal scores are never graded, so callers do
  not pass them in. A tied actual margin is rejected here.
- Every metric returns its sample size with its value. A metric with no
  eligible picks has ``value=None`` and ``n=0``; it is never reported as 0.
"""

import logging
import math
from collections.abc import Iterable
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Games whose absolute lock-time spread is at most this many points are "close".
CLOSE_GAME_SPREAD = 7.0

# Probabilities are clipped to [EPSILON, 1 - EPSILON] before taking logs.
EPSILON = 1e-15


@dataclass(frozen=True, slots=True)
class GradedPick:
    """One pick on a finished, non-cancelled game with a decided winner.

    ``home_win_probability`` and ``predicted_margin`` are ``None`` when the model
    does not output them. ``spread`` is ``None`` when no line was recorded at
    lock time.
    """

    pick_home: bool
    actual_home_margin: float
    home_win_probability: float | None = None
    predicted_margin: float | None = None
    spread: float | None = None

    def __post_init__(self) -> None:
        """Reject values that cannot be graded or would corrupt a metric."""
        if not math.isfinite(self.actual_home_margin) or self.actual_home_margin == 0:
            raise ValueError("actual_home_margin must be finite and non-zero")
        p = self.home_win_probability
        if p is not None and not (math.isfinite(p) and 0.0 <= p <= 1.0):
            raise ValueError("home_win_probability must be between 0 and 1")
        for name, value in (
            ("predicted_margin", self.predicted_margin),
            ("spread", self.spread),
        ):
            if value is not None and not math.isfinite(value):
                raise ValueError(f"{name} must be finite")

    @property
    def home_won(self) -> bool:
        """Return True when the home team won."""
        return self.actual_home_margin > 0

    @property
    def correct(self) -> bool:
        """Return True when the picked side won."""
        return self.pick_home == self.home_won


@dataclass(frozen=True, slots=True)
class MetricResult:
    """A metric value with the number of games behind it."""

    value: float | None
    n: int


@dataclass(frozen=True, slots=True)
class RecordResult:
    """A win-loss record with its sample size (``n = wins + losses``)."""

    wins: int
    losses: int

    @property
    def n(self) -> int:
        """Return the number of games in the record."""
        return self.wins + self.losses


def _rate(correct: int, n: int) -> MetricResult:
    """Return ``correct / n``, or an empty result when ``n`` is zero."""
    return MetricResult(value=correct / n if n else None, n=n)


def straight_up_accuracy(picks: Iterable[GradedPick]) -> MetricResult:
    """Return correct picks divided by graded picks."""
    graded = list(picks)
    return _rate(sum(p.correct for p in graded), len(graded))


def close_game_accuracy(
    picks: Iterable[GradedPick], threshold: float = CLOSE_GAME_SPREAD
) -> MetricResult:
    """Return straight-up accuracy on games with ``abs(spread) <= threshold``.

    Picks without a lock-time spread cannot be classified and are left out.
    """
    close = [p for p in picks if p.spread is not None and abs(p.spread) <= threshold]
    return _rate(sum(p.correct for p in close), len(close))


def vegas_favorite_is_home(spread: float) -> bool | None:
    """Return True if Vegas favors home, False if away, None for a pick'em."""
    if spread == 0:
        return None
    return spread < 0


def vegas_disagreement_record(picks: Iterable[GradedPick]) -> RecordResult:
    """Return the record on games where the pick differs from the Vegas favorite.

    A win is a game where the model's side won. Picks without a spread, and
    pick'em lines (no favorite), are left out.
    """
    wins = losses = 0
    for p in picks:
        if p.spread is None:
            continue
        favorite_home = vegas_favorite_is_home(p.spread)
        if favorite_home is None or favorite_home == p.pick_home:
            continue
        if p.correct:
            wins += 1
        else:
            losses += 1
    return RecordResult(wins=wins, losses=losses)


def brier_score(picks: Iterable[GradedPick]) -> MetricResult:
    """Return the mean squared error of the home win probability.

    Only picks with a probability count. Lower is better; always guessing 0.5
    scores 0.25.
    """
    errors = [
        (p.home_win_probability - (1.0 if p.home_won else 0.0)) ** 2
        for p in picks
        if p.home_win_probability is not None
    ]
    return MetricResult(sum(errors) / len(errors) if errors else None, len(errors))


def log_loss(picks: Iterable[GradedPick], epsilon: float = EPSILON) -> MetricResult:
    """Return the mean negative log likelihood of the outcome.

    Probabilities are clipped to ``[epsilon, 1 - epsilon]`` so a confident
    miss is large but finite. Only picks with a probability count.
    """
    if not 0 < epsilon < 0.5:
        raise ValueError("epsilon must be between 0 and 0.5")
    losses: list[float] = []
    for p in picks:
        if p.home_win_probability is None:
            continue
        clipped = min(max(p.home_win_probability, epsilon), 1.0 - epsilon)
        losses.append(-math.log(clipped if p.home_won else 1.0 - clipped))
    return MetricResult(sum(losses) / len(losses) if losses else None, len(losses))


def margin_mae(picks: Iterable[GradedPick]) -> MetricResult:
    """Return the mean absolute error of the predicted margin, in points.

    Only picks with a predicted margin count.
    """
    errors = [
        abs(p.predicted_margin - p.actual_home_margin)
        for p in picks
        if p.predicted_margin is not None
    ]
    return MetricResult(sum(errors) / len(errors) if errors else None, len(errors))
