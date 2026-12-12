"""Fit or default a model's margin parameters, once, with no lookahead.

``k`` and ``sigma`` are fitted on games from seasons **before** the season
being predicted (ADR 0006), with each game's composites computed from games
that kicked off before the first kickoff of that game's week. That cutoff is
never later than the game's own kickoff, so the fit cannot see a result it is
fitting. Once stored on the model they are never refitted, so a locked model
stays reproducible.
"""

import logging
from collections import defaultdict
from collections.abc import Iterator

from django.db import transaction
from django.db.models import Min, QuerySet

from predictions.models import PredictiveModel
from predictions.services.margin import (
    MIN_FIT_GAMES,
    FitSample,
    MarginParameters,
    default_parameters,
    fit_parameters,
)
from predictions.services.team_scores import normalization_of, score_teams_as_of
from stats.models import Game

logger = logging.getLogger(__name__)


def _finished_games(before_season: int) -> QuerySet[Game]:
    """Return graded games from seasons before ``before_season``.

    Cancelled games (completed with no scores) are left out.
    """
    return Game.objects.filter(
        season_id__lt=before_season,
        completed=True,
        cancelled=False,
        home_points__isnull=False,
        away_points__isnull=False,
        start_date__isnull=False,
    )


def build_fit_samples(
    model: PredictiveModel, target_season: int
) -> Iterator[FitSample]:
    """Yield one sample per finished game of earlier seasons that both teams can score."""
    games = _finished_games(target_season).select_related(
        "home_team_season", "away_team_season"
    )
    cutoffs = {
        (row["season_id"], row["season_type"], row["week"]): row["first"]
        for row in games.values("season_id", "season_type", "week").annotate(
            first=Min("start_date")
        )
    }
    by_week: defaultdict[tuple[int, str, int], list[Game]] = defaultdict(list)
    for game in games:
        by_week[(game.season_id, game.season_type, game.week)].append(game)
    for key, week_games in by_week.items():
        scores = score_teams_as_of(model, key[0], cutoffs[key]).scores
        for game in week_games:
            home = scores.get(game.home_team_season.team_id)
            away = scores.get(game.away_team_season.team_id)
            if home is None or away is None:
                continue
            if game.home_points is None or game.away_points is None:
                continue  # pragma: no cover  # filtered by _finished_games
            yield FitSample(
                season=game.season_id,
                home_composite=home.composite,
                away_composite=away.composite,
                home_margin=float(game.home_points - game.away_points),
                neutral_site=game.neutral_site,
            )


def compute_parameters(
    model: PredictiveModel, target_season: int, *, min_games: int = MIN_FIT_GAMES
) -> MarginParameters:
    """Return fitted (or default) parameters from seasons before ``target_season``.

    Stores nothing and ignores the model's own stored ``k`` and ``sigma``, which
    may have been fitted on seasons later than ``target_season``. A simulation
    of a past week (``simulation_estimates``) uses this so it never borrows a fit
    that saw the season it is simulating.
    """
    normalization = normalization_of(model)
    if _finished_games(target_season).count() < min_games:
        return default_parameters(normalization, model.hfa_points)
    return fit_parameters(
        build_fit_samples(model, target_season),
        target_season=target_season,
        normalization=normalization,
        hfa=model.hfa_points,
        min_games=min_games,
    )


def parameters_for(
    model: PredictiveModel, target_season: int, *, min_games: int = MIN_FIT_GAMES
) -> MarginParameters:
    """Return the model's margin parameters, fitting and storing them on first use.

    With fewer than ``min_games`` (default ``MIN_FIT_GAMES``) finished games in
    earlier seasons the documented defaults are stored instead (``params_fitted`` False). Already
    stored values are returned untouched.
    """
    if model.k is not None and model.sigma is not None:
        return MarginParameters(
            k=model.k,
            hfa=model.hfa_points,
            sigma=model.sigma,
            fitted=bool(model.params_fitted),
        )
    params = compute_parameters(model, target_season, min_games=min_games)
    with transaction.atomic():
        # Only the first writer wins, so two runs cannot store different values.
        PredictiveModel.objects.filter(pk=model.pk, k__isnull=True).update(
            k=params.k, sigma=params.sigma, params_fitted=params.fitted
        )
        model.refresh_from_db(fields=["k", "sigma", "params_fitted"])
    logger.info(
        "Model %s parameters: k=%s sigma=%s fitted=%s",
        model.pk,
        model.k,
        model.sigma,
        model.params_fitted,
    )
    if model.k is None or model.sigma is None:  # pragma: no cover
        raise RuntimeError("Margin parameters were not stored")
    return MarginParameters(
        k=model.k,
        hfa=model.hfa_points,
        sigma=model.sigma,
        fitted=bool(model.params_fitted),
    )
