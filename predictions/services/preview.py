"""Preview next week's picks for a model, without storing anything.

A preview is not a pick: it writes no ``Pick``, no snapshot and never locks the
model. It scores the teams from games played before *now*, exactly as the real
pick run does (``team_scores``), and uses the model's stored ``k`` and ``sigma``
if it has them. Before the first pick they are still blank, so the documented
defaults are shown and may be replaced by a fit when the model locks.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

from predictions.models import NoPickReason, PredictiveModel
from predictions.services.margin import MarginParameters, default_parameters, forecast
from predictions.services.team_scores import normalization_of, score_teams_as_of
from stats.models import Game

logger = logging.getLogger(__name__)

# Most games one preview lists; a full FBS/FCS week is well under this.
PREVIEW_LIMIT = 150


@dataclass(frozen=True, slots=True)
class PreviewRow:
    """One upcoming game and what the model would say about it today."""

    game: Game
    margin: float | None
    pick_home: bool | None
    home_win_probability: float | None
    toss_up: bool
    reason: NoPickReason | None


@dataclass(frozen=True, slots=True)
class Preview:
    """A week of games with their provisional forecasts.

    ``params_stored`` is False while the numbers are defaults the model has not
    stored yet; ``params.fitted`` then says nothing about a fit.
    """

    rows: tuple[PreviewRow, ...]
    params: MarginParameters
    params_stored: bool
    season: int | None
    week: int | None
    season_type: str | None
    as_of: datetime


def preview_parameters(model: PredictiveModel) -> tuple[MarginParameters, bool]:
    """Return the margin parameters to preview with, and whether they are stored."""
    if model.k is not None and model.sigma is not None:
        return (
            MarginParameters(
                k=model.k,
                hfa=model.hfa_points,
                sigma=model.sigma,
                fitted=bool(model.params_fitted),
            ),
            True,
        )
    return default_parameters(normalization_of(model), model.hfa_points), False


def _next_week_games(now: datetime) -> list[Game]:
    """Return the games of the earliest week that still has unplayed games."""
    upcoming = Game.objects.filter(
        start_date__gt=now, completed=False, cancelled=False
    ).select_related("home_team_season__team", "away_team_season__team")
    first = upcoming.order_by("start_date", "cfbd_id").first()
    if first is None:
        return []
    return list(
        upcoming.filter(
            season_id=first.season_id,
            season_type=first.season_type,
            week=first.week,
        ).order_by("start_date", "cfbd_id")[:PREVIEW_LIMIT]
    )


def preview_picks(model: PredictiveModel, *, now: datetime | None = None) -> Preview:
    """Return a not-locked forecast for the next week of games.

    ``model`` may be unsaved (the classification form previews a recipe before
    the model exists). Nothing is written. A team that cannot be scored gives
    a row with a reason and no forecast, never a guess.
    """
    moment = now or timezone.now()
    params, stored = preview_parameters(model)
    games = _next_week_games(moment)
    if not games:
        return Preview((), params, stored, None, None, None, moment)
    scores = score_teams_as_of(model, games[0].season_id, moment).scores
    rows: list[PreviewRow] = []
    for game in games:
        home = scores.get(game.home_team_season.team_id)
        away = scores.get(game.away_team_season.team_id)
        if home is None or away is None:
            if home is None and away is None:
                reason = NoPickReason.BOTH_UNSCORED
            else:
                reason = (
                    NoPickReason.HOME_UNSCORED
                    if home is None
                    else NoPickReason.AWAY_UNSCORED
                )
            rows.append(PreviewRow(game, None, None, None, False, reason))
            continue
        result = forecast(
            params, home.composite, away.composite, neutral_site=game.neutral_site
        )
        rows.append(
            PreviewRow(
                game,
                result.margin,
                result.pick_home,
                result.home_win_probability,
                result.toss_up,
                None,
            )
        )
    return Preview(
        tuple(rows),
        params,
        stored,
        games[0].season_id,
        games[0].week,
        games[0].season_type,
        moment,
    )
