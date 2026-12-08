"""Score every team as of a moment, from a model's frozen recipe.

The recipe is the model's ``config_snapshot``, never the ranking it came from.
Only games that kicked off strictly before ``cutoff`` are counted
(``rankings.services.as_of``), so a score made for a game can never see that
game or anything after the cutoff. Stats with no box-score source are left out
and listed, as in as-of-week rankings.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from predictions.models import PredictiveModel
from rankings.models.ranking_config import (
    MissingPolicy,
    Mode,
    Normalization,
    RankingConfig,
)
from rankings.services.as_of import build_as_of_matrix, split_availability
from rankings.services.game_points import (
    RuleSpec,
    load_team_games,
    score_game_points,
    standardize,
)
from rankings.services.scoring import (
    ScoringComponent,
    ScoringOptions,
    TeamScore,
    score_teams,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TeamScores:
    """Scores for every scoreable team as of ``cutoff``, keyed by team id."""

    cutoff: datetime
    scores: dict[int, TeamScore]
    available: tuple[str, ...]
    unavailable: tuple[str, ...]


def normalization_of(model: PredictiveModel) -> Normalization:
    """Return the normalization named in the model's frozen recipe."""
    return Normalization(model.config_snapshot["normalization"])


def snapshot_components(snapshot: dict[str, Any]) -> list[ScoringComponent]:
    """Return the scoring components stored in a recipe snapshot."""
    return [
        ScoringComponent(
            key=item["stat"],
            weight=Decimal(item["weight"]),
            higher_is_better=bool(item["higher_is_better"]),
        )
        for item in snapshot["components"]
    ]


def _score_points_as_of(
    snapshot: dict[str, Any], season: int, cutoff: datetime
) -> TeamScores:
    """Score a game-points recipe using only games that kicked off before ``cutoff``.

    The result is standardized to z-scores so the margin model can read it.
    """
    cohort = RankingConfig(
        cohort=snapshot["cohort"],
        conference_id=snapshot["conference"],
        aggregation=snapshot["aggregation"],
    )
    rules = [
        RuleSpec(
            kind=item["kind"],
            points=float(item["points"]),
            stat_key=item["stat"],
            comparison=item["comparison"],
            threshold=item["threshold"],
            margin_min=item["margin_min"],
            margin_max=item["margin_max"],
        )
        for item in snapshot["rules"]
    ]
    games, _count = load_team_games(
        cohort, season, {r.stat_key for r in rules if r.stat_key}, cutoff
    )
    result = standardize(score_game_points(games, rules, cohort.aggregation))
    return TeamScores(
        cutoff=cutoff,
        scores={score.team_id: score for score in result.scores},
        available=tuple(sorted({r.stat_key for r in rules if r.stat_key})),
        unavailable=(),
    )


def score_teams_as_of(
    model: PredictiveModel, season: int, cutoff: datetime
) -> TeamScores:
    """Score the model's cohort for ``season`` using games before ``cutoff``.

    The result has no entry for a team with no usable data (for example in
    week 1, or when every stat is unavailable at game level).
    """
    snapshot = model.config_snapshot
    if snapshot.get("mode") == Mode.POINTS:
        return _score_points_as_of(snapshot, season, cutoff)
    # An unsaved config carries the cohort and options the matrix query reads.
    cohort = RankingConfig(
        cohort=snapshot["cohort"],
        conference_id=snapshot["conference"],
        normalization=snapshot["normalization"],
        missing_policy=snapshot["missing_policy"],
    )
    components = snapshot_components(snapshot)
    available, unavailable = split_availability([c.key for c in components])
    if not available:
        return TeamScores(cutoff, {}, (), tuple(unavailable))
    usable = [c for c in components if c.key in available]
    matrix, _games = build_as_of_matrix(cohort, season, available, cutoff)
    options = ScoringOptions(
        normalization=Normalization(snapshot["normalization"]),
        missing_policy=MissingPolicy(snapshot["missing_policy"]),
    )
    result = score_teams(matrix, usable, options)
    return TeamScores(
        cutoff=cutoff,
        scores={score.team_id: score for score in result.scores},
        available=tuple(available),
        unavailable=tuple(unavailable),
    )
