"""Score teams with a formula: a team-by-stat matrix in, ranks out.

Pure, like ``rankings.services.scoring``: no ORM and no settings. Each team's
score is the formula's value for its stats, and teams are ranked by it, highest
first, with the same tie rule as weighted rankings (1, 2, 2, 4). Nothing is
normalized: a formula says exactly how stats combine, so a stat where lower is
better is written with a minus sign (``-team.points_allowed_per_game``).

Missing values are handled once per team, on the formula's value, using the
ranking's missing-value setting:

- ``EXCLUDE``: a team whose value is missing is left out.
- ``AVERAGE``: it is scored as the mean of the teams that have a value.
- ``WORST``: it is scored as the lowest value in the cohort.

A team is missing when a stat the formula reads is missing, or when the maths
has no answer for it (a zero divisor, ``log`` of zero or less, ``sqrt`` of a
negative number). If no team has a value there is nothing to rank, and the
result is empty with a warning.
"""

import logging
import math
from collections.abc import Mapping

from rankings.models.ranking_config import MissingPolicy
from rankings.services.formula import Formula, evaluate
from rankings.services.scoring import ScoringResult, TeamScore, rank_composites

logger = logging.getLogger(__name__)


def formula_values(
    matrix: Mapping[int, Mapping[str, float | None]], formula: Formula
) -> dict[int, float | None]:
    """Return ``{team id: formula value or None}`` for every team in ``matrix``."""
    return {team: evaluate(formula.root, row) for team, row in matrix.items()}


def score_formula(
    matrix: Mapping[int, Mapping[str, float | None]],
    formula: Formula,
    missing_policy: MissingPolicy = MissingPolicy.EXCLUDE,
) -> ScoringResult:
    """Score and rank every team in ``matrix`` by ``formula``.

    ``matrix`` maps team id to ``{stat key: value}`` and must hold every key in
    ``formula.variables`` (a missing key or ``None`` means no value). The result
    has no weights or per-stat contributions; each ``TeamScore.inputs`` holds
    the team's value for every stat the formula reads.
    """
    values = formula_values(matrix, formula)
    present = {team: value for team, value in values.items() if value is not None}
    if not present:
        return ScoringResult(
            scores=(),
            weights={},
            excluded=tuple(sorted(values)),
            warnings=("No team has a value for this formula.",),
        )
    fill: float | None = None
    if missing_policy == MissingPolicy.AVERAGE:
        fill = math.fsum(present.values()) / len(present)
    elif missing_policy == MissingPolicy.WORST:
        fill = min(present.values())
    composites: dict[int, float] = {}
    imputed: set[int] = set()
    excluded: list[int] = []
    for team in sorted(values):
        value = values[team]
        if value is not None:
            composites[team] = value
        elif fill is not None:
            composites[team] = fill
            imputed.add(team)
        else:
            excluded.append(team)
    ranks = rank_composites(composites)
    scores = sorted(
        (
            TeamScore(
                team_id=team,
                composite=composite,
                rank=ranks[team],
                contributions={},
                imputed=("formula",) if team in imputed else (),
                inputs={key: matrix[team].get(key) for key in formula.variables},
            )
            for team, composite in composites.items()
        ),
        key=lambda score: (score.rank, score.team_id),
    )
    logger.debug("Formula scored %d teams, %d excluded", len(scores), len(excluded))
    return ScoringResult(
        scores=tuple(scores), weights={}, excluded=tuple(excluded), warnings=()
    )
