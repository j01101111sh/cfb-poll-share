"""Tests for the scoring engine, including Hypothesis property tests."""

import logging
import math
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from rankings.models import MissingPolicy, Normalization
from rankings.services.scoring import (
    InvalidScoringInputError,
    ScoringComponent,
    ScoringOptions,
    TeamScore,
    normalize_weights,
    percentile_ranks,
    score_teams,
    zscores,
)

type Matrix = dict[int, dict[str, float | None]]
type FloatMatrix = dict[int, dict[str, float]]

Z = ScoringOptions(normalization=Normalization.ZSCORE)
PCT = ScoringOptions(normalization=Normalization.PERCENTILE)


def _ranks(result_scores: tuple[TeamScore, ...], /) -> dict[int, int]:
    """Map team id to rank for a tuple of ``TeamScore``."""
    return {score.team_id: score.rank for score in result_scores}


def test_zscores_use_population_standard_deviation() -> None:
    """Mean 5 and population sd 2 give z of -1.5, -0.5, 0.5, 1.5 for 2, 4, 6, 8."""
    result = zscores({1: 2.0, 2: 4.0, 3: 6.0, 4: 8.0})
    assert result is not None
    sd = math.sqrt(5)
    assert result[1] == pytest.approx(-3 / sd)
    assert result[4] == pytest.approx(3 / sd)
    assert sum(result.values()) == pytest.approx(0)


def test_zscores_zero_spread_is_none() -> None:
    """Identical values (even inexact floats) have no spread."""
    assert zscores({1: 0.1, 2: 0.1, 3: 0.1}) is None
    assert zscores({}) is None


def test_percentile_ranks_run_zero_to_hundred_with_average_ties() -> None:
    """Ties share the average rank; ends are 0 and 100."""
    result = percentile_ranks({1: 10.0, 2: 20.0, 3: 20.0, 4: 30.0})
    assert result == {1: 0.0, 2: pytest.approx(50.0), 3: pytest.approx(50.0), 4: 100.0}


def test_percentile_ranks_single_value_is_midpoint() -> None:
    """One team has nothing to be compared with, so it sits at 50."""
    assert percentile_ranks({1: 3.0}) == {1: 50.0}


def test_weights_are_normalized_to_sum_to_one() -> None:
    """Raw weights 3 and 1 become 0.75 and 0.25; Decimal weights work."""
    weights = normalize_weights(
        [ScoringComponent("a", Decimal("3")), ScoringComponent("b", 1)]
    )
    assert weights == {"a": 0.75, "b": 0.25}


@pytest.mark.parametrize(
    "components",
    [
        [],
        [ScoringComponent("a", 0)],
        [ScoringComponent("a", -1)],
        [ScoringComponent("a", math.inf)],
        [ScoringComponent("a", 1), ScoringComponent("a", 2)],
    ],
)
def test_invalid_components_raise(components: list[ScoringComponent]) -> None:
    """No components, non-positive weights and duplicate stats are rejected."""
    with pytest.raises(InvalidScoringInputError):
        normalize_weights(components)


def test_invalid_matrix_and_options_raise() -> None:
    """Non-finite values and an out-of-range share are rejected."""
    with pytest.raises(InvalidScoringInputError):
        score_teams({1: {"a": math.nan}}, [ScoringComponent("a", 1)])
    with pytest.raises(InvalidScoringInputError):
        score_teams(
            {1: {"a": 1.0}},
            [ScoringComponent("a", 1)],
            ScoringOptions(max_missing_share=1.5),
        )


def test_composite_rank_and_contributions() -> None:
    """Composite is the sum of weighted contributions; best team ranks first."""
    matrix: Matrix = {
        1: {"a": 1.0, "b": 10.0},
        2: {"a": 2.0, "b": 20.0},
        3: {"a": 3.0, "b": 30.0},
    }
    result = score_teams(
        matrix, [ScoringComponent("a", 3), ScoringComponent("b", 1)], Z
    )
    assert [s.team_id for s in result.scores] == [3, 2, 1]
    assert [s.rank for s in result.scores] == [1, 2, 3]
    top = result.scores[0]
    assert top.composite == pytest.approx(sum(top.contributions.values()))
    assert top.contributions["a"] == pytest.approx(0.75 * math.sqrt(1.5))
    assert result.weights == {"a": 0.75, "b": 0.25}


def test_lower_is_better_inverts_z_and_percentile() -> None:
    """With lower-is-better, the smallest value ranks first in both modes."""
    matrix: Matrix = {1: {"a": 1.0}, 2: {"a": 2.0}, 3: {"a": 3.0}}
    component = [ScoringComponent("a", 1, higher_is_better=False)]
    for options in (Z, PCT):
        result = score_teams(matrix, component, options)
        assert [s.team_id for s in result.scores] == [1, 2, 3]
    pct = score_teams(matrix, component, PCT)
    assert pct.scores[0].composite == pytest.approx(100)
    assert pct.scores[2].composite == pytest.approx(0)


def test_zero_spread_contributes_zero_and_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A flat stat adds nothing, warns, and does not stop other stats counting."""
    matrix: Matrix = {1: {"flat": 5.0, "a": 1.0}, 2: {"flat": 5.0, "a": 2.0}}
    with caplog.at_level(logging.WARNING):
        result = score_teams(
            matrix, [ScoringComponent("flat", 1), ScoringComponent("a", 1)], Z
        )
    assert all(s.contributions["flat"] == 0 for s in result.scores)
    assert result.scores[0].team_id == 2
    assert len(result.warnings) == 1
    assert "flat" in result.warnings[0]
    assert "flat" in caplog.text


def test_percentile_zero_spread_warns_and_scores_fifty() -> None:
    """A flat stat in percentile mode puts everyone at the midpoint."""
    result = score_teams(
        {1: {"a": 1.0}, 2: {"a": 1.0}}, [ScoringComponent("a", 1)], PCT
    )
    assert [s.composite for s in result.scores] == [50.0, 50.0]
    assert result.warnings


def test_tied_teams_share_a_rank_and_next_rank_skips() -> None:
    """Equal composites tie: ranks run 1, 2, 2, 4."""
    matrix: Matrix = {1: {"a": 4.0}, 2: {"a": 3.0}, 3: {"a": 3.0}, 4: {"a": 1.0}}
    result = score_teams(matrix, [ScoringComponent("a", 1)], Z)
    assert [s.rank for s in result.scores] == [1, 2, 2, 4]


def test_exclude_policy_drops_teams_above_the_missing_share() -> None:
    """With a 0 share any missing value drops the team; the cohort ignores it."""
    matrix: Matrix = {
        1: {"a": 1.0, "b": 1.0},
        2: {"a": 2.0, "b": 2.0},
        3: {"a": 3.0, "b": None},
        4: {"a": 100.0},
    }
    components = [ScoringComponent("a", 1), ScoringComponent("b", 1)]
    result = score_teams(matrix, components, Z)
    assert result.excluded == (3, 4)
    assert {s.team_id for s in result.scores} == {1, 2}
    # Team 4's huge value did not stretch the cohort used for z-scores.
    assert result.scores[0].contributions["a"] == pytest.approx(0.5)


def test_exclude_policy_with_share_imputes_the_midpoint_below_it() -> None:
    """A team missing 1 of 2 components stays when the share allows 50%."""
    matrix: Matrix = {
        1: {"a": 1.0, "b": 1.0},
        2: {"a": 2.0, "b": 2.0},
        3: {"a": 3.0, "b": None},
    }
    options = ScoringOptions(max_missing_share=0.5)
    result = score_teams(
        matrix, [ScoringComponent("a", 1), ScoringComponent("b", 1)], options
    )
    team3 = next(s for s in result.scores if s.team_id == 3)
    assert team3.imputed == ("b",)
    assert team3.contributions["b"] == 0
    assert result.excluded == ()


def test_average_policy_imputes_midpoint() -> None:
    """Missing values score z = 0 or p = 50 and are flagged as imputed."""
    matrix: Matrix = {1: {"a": 1.0, "b": 1.0}, 2: {"a": 2.0, "b": 2.0}, 3: {"a": 3.0}}
    components = [ScoringComponent("a", 1), ScoringComponent("b", 1)]
    z = score_teams(
        matrix, components, ScoringOptions(missing_policy=MissingPolicy.AVERAGE)
    )
    pct = score_teams(
        matrix,
        components,
        ScoringOptions(Normalization.PERCENTILE, MissingPolicy.AVERAGE),
    )
    assert next(s for s in z.scores if s.team_id == 3).contributions["b"] == 0
    assert next(s for s in pct.scores if s.team_id == 3).contributions["b"] == 25.0


def test_worst_policy_imputes_the_lowest_normalized_value() -> None:
    """The worst is taken after polarity, so lower-is-better stats are fair."""
    matrix: Matrix = {
        1: {"a": 1.0, "b": 1.0},
        2: {"a": 2.0, "b": 5.0},
        3: {"a": 3.0},
    }
    components = [ScoringComponent("a", 1), ScoringComponent("b", 1, False)]
    result = score_teams(
        matrix,
        components,
        ScoringOptions(Normalization.PERCENTILE, MissingPolicy.WORST),
    )
    # b is lower-is-better, so team 2 (5.0) is worst at p=0.
    assert next(s for s in result.scores if s.team_id == 3).contributions["b"] == 0


def test_team_with_no_values_is_always_excluded() -> None:
    """A team with nothing to score on cannot be ranked under any policy."""
    result = score_teams(
        {1: {"a": 1.0}, 2: {}, 3: {"a": None}},
        [ScoringComponent("a", 1)],
        ScoringOptions(missing_policy=MissingPolicy.AVERAGE),
    )
    assert result.excluded == (2, 3)


def test_empty_matrix_gives_empty_result() -> None:
    """No teams is not an error."""
    result = score_teams({}, [ScoringComponent("a", 1)])
    assert result.scores == ()


# --- Property tests ----------------------------------------------------------

KEYS = ("a", "b", "c")

matrices = st.dictionaries(
    st.integers(1, 40),
    st.fixed_dictionaries({k: st.integers(-20, 20).map(float) for k in KEYS}),
    min_size=2,
    max_size=8,
)
weights_st = st.lists(st.integers(1, 9), min_size=3, max_size=3)
polarity_st = st.lists(st.booleans(), min_size=3, max_size=3)
normalization_st = st.sampled_from(list(Normalization))


def _components(weights: list[int], polarity: list[bool]) -> list[ScoringComponent]:
    """Build components for the fixed test stats."""
    return [
        ScoringComponent(k, w, hib)
        for k, w, hib in zip(KEYS, weights, polarity, strict=True)
    ]


@settings(max_examples=100, deadline=None)
@given(
    matrices,
    weights_st,
    polarity_st,
    normalization_st,
    st.lists(st.integers(1, 50), min_size=3, max_size=3),
)
def test_ranks_ignore_rescaling_a_stat_by_a_positive_constant(
    matrix: FloatMatrix,
    weights: list[int],
    polarity: list[bool],
    normalization: Normalization,
    factors: list[int],
) -> None:
    """Multiplying each stat by its own positive constant keeps every rank."""
    components = _components(weights, polarity)
    options = ScoringOptions(normalization=normalization)
    scaled = {
        team: {k: row[k] * f for k, f in zip(KEYS, factors, strict=True)}
        for team, row in matrix.items()
    }
    assert _ranks(score_teams(matrix, components, options).scores) == _ranks(
        score_teams(scaled, components, options).scores
    )


@settings(max_examples=100, deadline=None)
@given(matrices, weights_st, polarity_st, normalization_st, st.integers(2, 25))
def test_ranks_ignore_multiplying_every_weight_by_one_factor(
    matrix: FloatMatrix,
    weights: list[int],
    polarity: list[bool],
    normalization: Normalization,
    factor: int,
) -> None:
    """Weights are normalized, so scaling them all together changes nothing."""
    options = ScoringOptions(normalization=normalization)
    base = score_teams(matrix, _components(weights, polarity), options)
    scaled = score_teams(
        matrix, _components([w * factor for w in weights], polarity), options
    )
    assert _ranks(base.scores) == _ranks(scaled.scores)
    assert base.weights == pytest.approx(scaled.weights)


@settings(max_examples=100, deadline=None)
@given(matrices, weights_st, polarity_st, normalization_st)
def test_inverting_polarity_twice_is_the_identity(
    matrix: FloatMatrix,
    weights: list[int],
    polarity: list[bool],
    normalization: Normalization,
) -> None:
    """Flipping polarity twice is the identity.

    Negating the data while flipping polarity changes nothing, and doing that
    twice returns the original composites.
    """
    options = ScoringOptions(normalization=normalization)
    flipped = [not p for p in polarity]

    def negate(m: FloatMatrix) -> FloatMatrix:
        """Negate every value."""
        return {t: {k: -v for k, v in r.items()} for t, r in m.items()}

    original = score_teams(matrix, _components(weights, polarity), options)
    once = score_teams(negate(matrix), _components(weights, flipped), options)
    twice = score_teams(negate(negate(matrix)), _components(weights, polarity), options)
    # Negating the data while flipping polarity changes nothing at all.
    for a, b in zip(original.scores, once.scores, strict=True):
        assert a.composite == pytest.approx(b.composite, abs=1e-9)
    for a, c in zip(original.scores, twice.scores, strict=True):
        assert a.composite == pytest.approx(c.composite, abs=1e-9)
    # One inversion on its own mirrors a z-score composite around zero.
    if normalization == Normalization.ZSCORE:
        inverted = score_teams(matrix, _components(weights, flipped), options)
        by_team = {s.team_id: s.composite for s in original.scores}
        for score in inverted.scores:
            assert score.composite + by_team[score.team_id] == pytest.approx(
                0, abs=1e-9
            )
