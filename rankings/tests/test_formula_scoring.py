"""Tests for scoring teams with a formula (pure, no database)."""

import pytest

from rankings.models import MissingPolicy
from rankings.services.formula import parse_formula
from rankings.services.formula_scoring import score_formula

MATRIX: dict[int, dict[str, float | None]] = {
    1: {"team.a": 10.0, "team.b": 2.0},
    2: {"team.a": 8.0, "team.b": 4.0},
    3: {"team.a": 6.0, "team.b": 0.0},
    4: {"team.a": None, "team.b": 1.0},
}


def test_teams_are_ranked_by_the_formula_value() -> None:
    """The highest value ranks first and the inputs are reported."""
    result = score_formula(MATRIX, parse_formula("a - b"))
    assert [(s.team_id, s.rank, s.composite) for s in result.scores] == [
        (1, 1, 8.0),
        (3, 2, 6.0),
        (2, 3, 4.0),
    ]
    assert result.excluded == (4,)
    assert result.scores[0].inputs == {"team.a": 10.0, "team.b": 2.0}
    assert result.weights == {}


def test_ties_share_a_rank() -> None:
    """Equal values tie and the next rank skips ahead."""
    matrix: dict[int, dict[str, float | None]] = {
        1: {"team.a": 5.0},
        2: {"team.a": 5.0},
        3: {"team.a": 1.0},
    }
    result = score_formula(matrix, parse_formula("a"))
    assert [s.rank for s in result.scores] == [1, 1, 3]


def test_a_zero_divisor_is_missing_for_that_team_only() -> None:
    """Division by zero removes just the affected team."""
    result = score_formula(MATRIX, parse_formula("a / b"))
    assert [s.team_id for s in result.scores] == [1, 2]
    assert 3 in result.excluded


def test_average_policy_scores_a_missing_team_as_the_mean() -> None:
    """With ``average`` a team with no value gets the mean and is flagged."""
    result = score_formula(MATRIX, parse_formula("a - b"), MissingPolicy.AVERAGE)
    by_team = {s.team_id: s for s in result.scores}
    assert by_team[4].composite == pytest.approx(6.0)
    assert by_team[4].imputed == ("formula",)
    assert by_team[1].imputed == ()
    assert result.excluded == ()


def test_worst_policy_scores_a_missing_team_as_the_lowest() -> None:
    """With ``worst`` a team with no value gets the cohort minimum."""
    result = score_formula(MATRIX, parse_formula("a - b"), MissingPolicy.WORST)
    by_team = {s.team_id: s for s in result.scores}
    assert by_team[4].composite == 4.0
    assert by_team[4].rank == 3  # ties the lowest real team


def test_nobody_has_a_value() -> None:
    """When no team can be scored the result is empty and says why."""
    result = score_formula(MATRIX, parse_formula("a / 0"), MissingPolicy.AVERAGE)
    assert result.scores == ()
    assert set(result.excluded) == {1, 2, 3, 4}
    assert result.warnings


def test_empty_matrix() -> None:
    """No teams gives an empty result."""
    assert score_formula({}, parse_formula("a")).scores == ()
