"""Project one hypothetical game between two teams with a predictive model.

The matchup comparator (E11-04) uses this for its optional projection. It is an
*unlocked preview*: it is not a pick, writes nothing (no ``Pick``, no snapshot)
and never locks the model. Teams are scored from games played before *now*,
exactly as the real pick run does (``team_scores``), with the model's stored
``k`` and ``sigma`` or, before its first pick, the documented defaults.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from django.utils import timezone

from predictions.models import PredictiveModel
from predictions.services.margin import forecast
from predictions.services.preview import preview_parameters
from predictions.services.team_scores import score_teams_as_of

logger = logging.getLogger(__name__)


class Site(StrEnum):
    """Where the hypothetical game is played."""

    NEUTRAL = "neutral"
    A_HOME = "a-home"
    B_HOME = "b-home"


@dataclass(frozen=True, slots=True)
class MatchupProjection:
    """A forecast from team A's side, or the reason there is none.

    ``margin_a`` is positive when team A is ahead. ``unscored`` lists the
    teams (``"a"``/``"b"``) the model could not score.
    """

    site: Site
    margin_a: float | None
    win_probability_a: float | None
    toss_up: bool
    params_stored: bool
    hfa: float
    as_of: datetime
    unscored: tuple[str, ...]


def project_matchup(
    model: PredictiveModel,
    season: int,
    team_a_id: int,
    team_b_id: int,
    site: Site,
    *,
    now: datetime | None = None,
) -> MatchupProjection:
    """Forecast team A against team B in ``season`` at ``site``.

    Never stores anything. A team the model cannot score gives no forecast,
    never a guess.
    """
    moment = now or timezone.now()
    params, stored = preview_parameters(model)
    scores = score_teams_as_of(model, season, moment).scores
    a = scores.get(team_a_id)
    b = scores.get(team_b_id)
    unscored = tuple(side for side, score in (("a", a), ("b", b)) if score is None)
    base = {
        "site": site,
        "params_stored": stored,
        "hfa": params.hfa,
        "as_of": moment,
        "unscored": unscored,
    }
    if a is None or b is None:
        return MatchupProjection(
            margin_a=None, win_probability_a=None, toss_up=False, **base
        )
    # The forecast is from the home team's side; team A is home unless B is.
    a_is_home = site != Site.B_HOME
    home, away = (a, b) if a_is_home else (b, a)
    result = forecast(
        params,
        home.composite,
        away.composite,
        neutral_site=site == Site.NEUTRAL,
    )
    sign = 1.0 if a_is_home else -1.0
    return MatchupProjection(
        margin_a=sign * result.margin if not result.toss_up else 0.0,
        win_probability_a=(
            result.home_win_probability
            if a_is_home
            else 1.0 - result.home_win_probability
        ),
        toss_up=result.toss_up,
        **base,
    )
