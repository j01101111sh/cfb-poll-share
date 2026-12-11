"""Estimate every game from a past week on, from one frozen ranking (#521).

A simulation asks "how good would this model have been from week W on?". The
teams are rated once, from games that kicked off before the first kickoff of
week W (``rankings.services.as_of``), and that one rating is used for every
later game. It is never refreshed.

This module is the *estimating* half. It never reads a final score: games are
loaded with their score columns deferred, and ``simulation_grading`` is the only
module that joins finals back in. Nothing here is stored, and nothing here is a
pick, so none of it reaches graded picks, the scorecard or the leaderboard.

No lookahead: the margin parameters are fitted on seasons strictly before the
simulated one (``parameters.compute_parameters``), never taken from the model's
stored ``k`` and ``sigma``, which may have seen later games.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

from predictions.models import PredictiveModel
from predictions.services.game_estimates import GameEstimate, estimate_games
from predictions.services.margin import MarginParameters
from predictions.services.parameters import compute_parameters
from predictions.services.team_scores import score_teams_as_of
from rankings.services.as_of import cutoff_for_week
from rankings.services.scoring import InvalidScoringInputError
from stats.models import Game
from stats.models.game import SeasonType

logger = logging.getLogger(__name__)

# Shown beside every result so it is never mistaken for a tracked pick.
LABEL = "Simulation, not a tracked pick"


class SimulationError(ValueError):
    """The simulation cannot run; the message says why and is safe to show."""


@dataclass(frozen=True, slots=True)
class SimulatedGame:
    """One game to estimate. It carries no score."""

    game_id: int
    week: int
    kickoff: datetime
    neutral_site: bool
    home: str
    away: str
    estimate: GameEstimate | None


@dataclass(frozen=True, slots=True)
class SimulationEstimates:
    """Everything the model said, before any final score is looked at."""

    model_slug: str
    season: int
    week: int
    cutoff: datetime
    params: MarginParameters
    games: tuple[SimulatedGame, ...]
    teams_rated: int
    label: str = LABEL


def estimate_from_week(
    model: PredictiveModel, season: int, week: int, *, now: datetime | None = None
) -> SimulationEstimates:
    """Rate teams as of week ``week`` and estimate every regular-season game from it on.

    Raises ``SimulationError`` for week 1 (no earlier games to learn from), a
    week that has not started yet, or a season with no dated games that week.
    """
    moment = now or timezone.now()
    if week < 2:
        raise SimulationError(
            "Week 1 has no earlier games to rate teams from. Pick week 2 or later."
        )
    cutoff = cutoff_for_week(season, SeasonType.REGULAR, week)
    if cutoff is None:
        raise SimulationError(f"No games with a kickoff time in week {week}.")
    if cutoff > moment:
        raise SimulationError(f"Week {week} has not started yet.")
    try:
        rated = score_teams_as_of(model, season, cutoff).scores
    except InvalidScoringInputError:
        rated = {}
    if not rated:
        raise SimulationError(
            "No team could be rated from the games before that week. "
            "Check that box scores are loaded."
        )
    params = compute_parameters(model, season)
    # Scores stay deferred so this half cannot read a result by accident.
    games = list(
        Game.objects.filter(
            season_id=season,
            season_type=SeasonType.REGULAR,
            week__gte=week,
            cancelled=False,
            start_date__isnull=False,
        )
        .defer("home_points", "away_points")
        .select_related("home_team_season__team", "away_team_season__team")
        .order_by("start_date", "cfbd_id")
    )
    estimates = estimate_games(model, season, games, cutoff, params)
    simulated = tuple(
        SimulatedGame(
            game_id=game.pk,
            week=game.week,
            kickoff=game.start_date,  # ty: ignore[invalid-argument-type]  # filtered to dated games above
            neutral_site=game.neutral_site,
            home=game.home_team_season.team.school,
            away=game.away_team_season.team.school,
            estimate=estimates[game.pk],
        )
        for game in games
    )
    logger.info(
        "Simulated model %s from week %s of %s: %d games",
        model.pk,
        week,
        season,
        len(games),
    )
    return SimulationEstimates(
        model_slug=model.slug,
        season=season,
        week=week,
        cutoff=cutoff,
        params=params,
        games=simulated,
        teams_rated=len(rated),
    )
