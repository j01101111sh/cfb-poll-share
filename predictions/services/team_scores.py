"""Score every team as of a moment, from a model's frozen recipe.

The recipe is the model's ``config_snapshot``, never the ranking it came from.
Only games that kicked off strictly before ``cutoff`` are counted
(``rankings.services.as_of``), so a score made for a game can never see that
game or anything after the cutoff. Stats with no box-score source are left out
and listed, as in as-of-week rankings.
"""

import logging
from dataclasses import dataclass, replace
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
from rankings.services.formula import parse_formula
from rankings.services.formula_scoring import score_formula
from rankings.services.game_filter import GameFilter
from rankings.services.game_points import (
    RuleSpec,
    load_team_games,
    score_game_points,
    standardize,
)
from rankings.services.rule_conditions import RuleConditions
from rankings.services.scoring import (
    ScoringComponent,
    ScoringOptions,
    TeamScore,
    score_teams,
    zscores,
)
from rankings.services.stage_config import snapshot_specs
from rankings.services.stages import all_stat_keys, score_stages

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


def prior_fields(prior: dict[str, Any] | None) -> dict[str, Any]:
    """Return the ``RankingConfig`` fields for a snapshot's frozen prior-season setting."""
    if prior is None:
        return {}
    return {
        "prior_mode": prior["mode"],
        "prior_weight": Decimal(prior["weight"]),
        "prior_decay_games": prior["decay_games"] or 1,
    }


def adjust_fields(adjust: dict[str, Any] | None) -> dict[str, Any]:
    """Return the ``RankingConfig`` fields for a snapshot's frozen adjustment."""
    if adjust is None:
        return {}
    return {
        "adjust_penalty": Decimal(adjust["penalty"]),
        "adjust_home_field": adjust["home_field"],
    }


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
            tier=item.get("tier"),
            conditions=RuleConditions.from_dict(item.get("conditions", {})),
        )
        for item in snapshot["rules"]
    ]
    games, _count = load_team_games(
        cohort,
        season,
        {r.stat_key for r in rules if r.stat_key},
        cutoff,
        conditions=[r.conditions for r in rules],
    )
    result = standardize(score_game_points(games, rules, cohort.aggregation))
    return TeamScores(
        cutoff=cutoff,
        scores={score.team_id: score for score in result.scores},
        available=tuple(sorted({r.stat_key for r in rules if r.stat_key})),
        unavailable=(),
    )


def _staged_scores_as_of(
    snapshot: dict[str, Any], cohort: RankingConfig, season: int, cutoff: datetime
) -> TeamScores:
    """Score a multi-step model's cohort using only games before ``cutoff``.

    Like a formula, the graph needs every stat any stage reads, so if one has no
    box-score source no team is scored and the stats are listed as unavailable.
    The final composites are standardized so the margin model can read them.
    """
    specs = snapshot_specs(snapshot["stages"])
    keys = all_stat_keys(specs)
    available, unavailable = split_availability(keys, filtered=cohort.has_game_filter)
    if unavailable:
        return TeamScores(cutoff, {}, (), tuple(unavailable))
    matrix, _games = build_as_of_matrix(cohort, season, available, cutoff)
    options = ScoringOptions(
        normalization=Normalization(snapshot["stage_normalization"]),
        missing_policy=MissingPolicy(snapshot["missing_policy"]),
    )
    result = standardize(score_stages(matrix, specs, options, snapshot["stage_pass"]))
    return TeamScores(
        cutoff, {s.team_id: s for s in result.scores}, tuple(available), ()
    )


def _formula_scores_as_of(
    snapshot: dict[str, Any], cohort: RankingConfig, season: int, cutoff: datetime
) -> TeamScores:
    """Score a formula model's cohort using only games before ``cutoff``.

    A formula needs every stat it reads, so if any has no box-score source no
    team is scored and the stats are listed as unavailable. Otherwise each
    team's formula value is standardized across the teams scored at this
    cutoff (a z-score), so the margin parameters of ADR 0006 apply as for a
    weighted model. The raw value is kept in ``contributions["formula_value"]``.
    Standardizing uses only the cohort's values as of the cutoff.
    """
    formula = parse_formula(snapshot["formula"])
    available, unavailable = split_availability(
        list(formula.variables), filtered=cohort.has_game_filter
    )
    if unavailable:
        return TeamScores(cutoff, {}, (), tuple(unavailable))
    matrix, _games = build_as_of_matrix(cohort, season, available, cutoff)
    result = score_formula(matrix, formula, MissingPolicy(snapshot["missing_policy"]))
    standard = zscores({score.team_id: score.composite for score in result.scores})
    scores = {
        score.team_id: replace(
            score,
            # No spread (or one team) has no z-score: every team is average.
            composite=0.0 if standard is None else standard[score.team_id],
            contributions={"formula_value": score.composite},
        )
        for score in result.scores
    }
    return TeamScores(cutoff, scores, tuple(available), ())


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
        **prior_fields(snapshot.get("prior")),
        recency_half_life_weeks=snapshot.get("recency_half_life_weeks"),
        **adjust_fields(snapshot.get("adjust")),
        **GameFilter.from_snapshot(snapshot.get("game_filter")).config_fields(),
    )
    if snapshot.get("mode") == Mode.STAGED:
        return _staged_scores_as_of(snapshot, cohort, season, cutoff)
    if snapshot.get("formula"):
        return _formula_scores_as_of(snapshot, cohort, season, cutoff)
    components = snapshot_components(snapshot)
    available, unavailable = split_availability(
        [c.key for c in components], filtered=cohort.has_game_filter
    )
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
