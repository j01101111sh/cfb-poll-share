"""Per-game win estimates from one frozen set of team ratings.

The teams are scored once, from games that kicked off strictly before
``cutoff`` (``team_scores``), and every game is forecast from those same scores
with the model's margin parameters (ADR 0006). Nothing is stored and nothing
here is a pick: an estimate for a game that has not locked is provisional
(ADR 0011). A side the model cannot score gives no estimate, never a guess.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from predictions.models import PredictiveModel
from predictions.services.margin import MarginParameters, forecast
from predictions.services.preview import preview_parameters
from predictions.services.team_scores import score_teams_as_of
from stats.models import Game

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class GameEstimate:
    """A provisional forecast for one game, from the home team's side."""

    game_id: int
    margin: float
    home_win_probability: float
    toss_up: bool


def estimate_games(
    model: PredictiveModel,
    season: int,
    games: Iterable[Game],
    cutoff: datetime,
    params: MarginParameters | None = None,
) -> dict[int, GameEstimate | None]:
    """Return an estimate (or None if a side is unscored) for each game id.

    Ratings use only games that kicked off before ``cutoff``, so passing an
    earlier cutoff shows what the model would have said then. ``params``
    defaults to the model's stored (or documented default) parameters.
    """
    used = params if params is not None else preview_parameters(model)[0]
    scores = score_teams_as_of(model, season, cutoff).scores
    estimates: dict[int, GameEstimate | None] = {}
    for game in games:
        home = scores.get(game.home_team_season.team_id)
        away = scores.get(game.away_team_season.team_id)
        if home is None or away is None:
            estimates[game.pk] = None
            continue
        result = forecast(
            used, home.composite, away.composite, neutral_site=game.neutral_site
        )
        estimates[game.pk] = GameEstimate(
            game_id=game.pk,
            margin=result.margin,
            home_win_probability=result.home_win_probability,
            toss_up=result.toss_up,
        )
    logger.debug("Estimated %d games as of %s", len(estimates), cutoff)
    return estimates
