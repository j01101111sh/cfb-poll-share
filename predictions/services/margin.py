"""Turn a composite score gap into a predicted margin and a win probability.

This module is pure (no ORM, no settings), so it is tested on plain numbers.
The decision behind every constant is in ADR 0006
(``docs/adr/0006-composite-to-margin-and-win-probability.md``).

Conventions:

- A margin is always **home score minus away score**. Positive favors home.
- A composite is the value from the ranking scoring engine, computed as of
  kickoff (never from a season-to-date snapshot, see ADR 0005).
- Nothing here knows the Vegas sign convention. CFBD spreads are home-side
  with negative meaning home favored, so spread = -margin. E9 converts at the
  edge.
"""

import logging
import math
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import NormalDist

from rankings.models.ranking_config import Normalization

logger = logging.getLogger(__name__)

# Points of margin per one composite unit when there is not enough history.
# Z-score composites have a spread near 1 per team, and a typical FBS team's
# strength spreads about 10 points, so one z-unit is worth about 10 points.
# Percentile composites run 0 to 100 with a standard deviation near 29, so
# 10 / 29 is about 0.35 points per percentile point.
DEFAULT_K: dict[Normalization, float] = {
    Normalization.ZSCORE: 10.0,
    Normalization.PERCENTILE: 0.35,
}

# Home-field advantage in points, entered by the model author in the same units
# as the margin. 2.5 is a conservative modern FBS estimate.
DEFAULT_HFA = 2.5

# Standard deviation of (actual margin - predicted margin) in points, used when
# there is not enough history to measure it. Single FBS games miss the point
# spread by roughly this much.
DEFAULT_SIGMA = 13.5

# Fewest prior-season games that a fit needs. Below this, defaults are used.
MIN_FIT_GAMES = 200

# A margin this close to zero counts as exactly zero (float noise).
TIE_TOLERANCE = 1e-9

_NORMAL = NormalDist()


@dataclass(frozen=True, slots=True)
class MarginParameters:
    """The three numbers that turn a composite gap into a forecast."""

    k: float
    hfa: float
    sigma: float
    fitted: bool

    def __post_init__(self) -> None:
        """Reject parameters that would make a forecast meaningless."""
        if not (math.isfinite(self.k) and self.k > 0):
            raise ValueError("k must be a positive number")
        if not math.isfinite(self.hfa):
            raise ValueError("hfa must be a finite number")
        if not (math.isfinite(self.sigma) and self.sigma > 0):
            raise ValueError("sigma must be a positive number")


@dataclass(frozen=True, slots=True)
class FitSample:
    """One finished game, with the composites known before its kickoff."""

    season: int
    home_composite: float
    away_composite: float
    home_margin: float
    neutral_site: bool


@dataclass(frozen=True, slots=True)
class Forecast:
    """A forecast for one game."""

    margin: float
    home_win_probability: float
    pick_home: bool
    toss_up: bool


def default_parameters(
    normalization: Normalization, hfa: float = DEFAULT_HFA
) -> MarginParameters:
    """Return the documented defaults for a normalization."""
    return MarginParameters(
        k=DEFAULT_K[normalization], hfa=hfa, sigma=DEFAULT_SIGMA, fitted=False
    )


def home_advantage(params: MarginParameters, *, neutral_site: bool) -> float:
    """Return the HFA term: zero at a neutral site."""
    return 0.0 if neutral_site else params.hfa


def predicted_margin(
    params: MarginParameters,
    home_composite: float,
    away_composite: float,
    *,
    neutral_site: bool,
) -> float:
    """Return ``k * (home - away) + HFA``, with HFA zero at neutral sites."""
    gap = home_composite - away_composite
    return params.k * gap + home_advantage(params, neutral_site=neutral_site)


def win_probability(margin: float, sigma: float) -> float:
    """Return P(home wins) as the normal CDF of ``margin / sigma``."""
    return _NORMAL.cdf(margin / sigma)


def forecast(
    params: MarginParameters,
    home_composite: float,
    away_composite: float,
    *,
    neutral_site: bool,
) -> Forecast:
    """Forecast one game.

    A margin of exactly zero is a toss-up: the pick is the home team and the
    probability is exactly 0.5 (ADR 0006).
    """
    margin = predicted_margin(
        params, home_composite, away_composite, neutral_site=neutral_site
    )
    toss_up = abs(margin) <= TIE_TOLERANCE
    if toss_up:
        margin = 0.0
    return Forecast(
        margin=margin,
        home_win_probability=0.5 if toss_up else win_probability(margin, params.sigma),
        pick_home=margin >= 0.0,
        toss_up=toss_up,
    )


def fit_parameters(
    samples: Iterable[FitSample],
    *,
    target_season: int,
    normalization: Normalization,
    hfa: float = DEFAULT_HFA,
    min_games: int = MIN_FIT_GAMES,
) -> MarginParameters:
    """Fit ``k`` and ``sigma`` on seasons strictly before ``target_season``.

    ``k`` is least squares through the origin on the margin left after removing
    HFA. ``sigma`` is the residual standard deviation. Samples from
    ``target_season`` or later are ignored, so a fit can never see the season
    it will be used to predict. With too few games, or a fitted ``k`` that is
    not positive, the documented defaults are returned.
    """
    prior = [s for s in samples if s.season < target_season]
    if len(prior) < min_games:
        logger.info(
            "Using default margin parameters: %d prior games, need %d",
            len(prior),
            min_games,
        )
        return default_parameters(normalization, hfa)

    xs = [s.home_composite - s.away_composite for s in prior]
    ys = [s.home_margin - (0.0 if s.neutral_site else hfa) for s in prior]
    sxx = sum(x * x for x in xs)
    if sxx <= 0:
        return default_parameters(normalization, hfa)
    k = sum(x * y for x, y in zip(xs, ys, strict=True)) / sxx
    if not math.isfinite(k) or k <= 0:
        logger.warning("Fitted k=%s is not positive, using defaults", k)
        return default_parameters(normalization, hfa)

    # One parameter (k) was fitted, so divide by n - 1.
    residuals = sum((y - k * x) ** 2 for x, y in zip(xs, ys, strict=True))
    sigma = math.sqrt(residuals / (len(prior) - 1))
    if sigma <= 0:
        return default_parameters(normalization, hfa)
    return MarginParameters(k=k, hfa=hfa, sigma=sigma, fitted=True)
