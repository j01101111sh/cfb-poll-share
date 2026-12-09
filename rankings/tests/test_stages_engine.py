"""Tests for the pure multi-step engine: graph rules, score and rank passing, gaps."""

import math

import pytest

from rankings.models import MissingPolicy, StagePass
from rankings.services.formula import parse_formula
from rankings.services.scoring import ScoringComponent, ScoringOptions, ScoringResult
from rankings.services.stages import (
    MAX_DEPTH,
    MAX_STAGES,
    StageSpec,
    all_stat_keys,
    neutrality_warnings,
    score_stages,
    stage_key,
    validate_graph,
)

# Team 1 has the best offense (points), team 2 the best defense (allowed, lower is better).
MATRIX: dict[int, dict[str, float | None]] = {
    1: {"team.pts": 40.0, "team.allowed": 30.0},
    2: {"team.pts": 30.0, "team.allowed": 10.0},
    3: {"team.pts": 20.0, "team.allowed": 20.0},
}
ROOT = math.sqrt(1.5)


def offense() -> StageSpec:
    """Return a stats stage on points scored."""
    return StageSpec("Offense", components=(ScoringComponent("team.pts", 1),))


def defense() -> StageSpec:
    """Return a stats stage on points allowed (lower is better)."""
    return StageSpec(
        "Defense", components=(ScoringComponent("team.allowed", 1, False),)
    )


def final(*inputs: tuple[int, float], name: str = "Final") -> StageSpec:
    """Return a combine stage over the given ``(stage index, weight)`` inputs."""
    return StageSpec(name, inputs=inputs)


def order(result: ScoringResult) -> list[int]:
    """Return team ids best first."""
    return [score.team_id for score in result.scores]


def test_score_mode_averages_standardized_scores() -> None:
    """Each stage becomes a z-score, then the final is their weighted mean."""
    result = score_stages(MATRIX, [offense(), defense(), final((0, 1), (1, 1))])
    by_team = {s.team_id: s for s in result.scores}
    assert order(result) == [2, 1, 3]
    assert by_team[2].composite == pytest.approx(ROOT / 2)
    assert by_team[1].composite == pytest.approx(0.0)
    assert by_team[3].composite == pytest.approx(-ROOT / 2)
    assert result.weights == {"stage:0": 0.5, "stage:1": 0.5}
    # Contributions are the weight share times the input's z-score and add up.
    assert sum(by_team[2].contributions.values()) == pytest.approx(by_team[2].composite)
    assert by_team[2].contributions[stage_key(1)] == pytest.approx(0.5 * ROOT)


def test_weights_shift_the_final_order() -> None:
    """A heavier offense puts the best offense first."""
    result = score_stages(MATRIX, [offense(), defense(), final((0, 3), (1, 1))])
    assert order(result) == [1, 2, 3]
    assert result.weights["stage:0"] == pytest.approx(0.75)


def test_rank_mode_averages_ranks() -> None:
    """Passing ranks gives the consensus step's weighted mean rank, higher composite is better."""
    result = score_stages(
        MATRIX,
        [offense(), defense(), final((0, 1), (1, 1))],
        stage_pass=StagePass.RANK,
    )
    by_team = {s.team_id: s for s in result.scores}
    # Ranks: offense 1,2,3 and defense 3,1,2, so the mean ranks are 2, 1.5, 2.5.
    assert order(result) == [2, 1, 3]
    assert by_team[2].composite == pytest.approx(4 - 1.5)
    assert by_team[3].composite == pytest.approx(4 - 2.5)
    assert sum(by_team[1].contributions.values()) == pytest.approx(by_team[1].composite)


def test_rank_mode_ignores_how_far_apart_teams_are() -> None:
    """A runaway leader counts the same as a narrow one when ranks are passed."""
    runaway = {
        1: {"team.pts": 1000.0, "team.allowed": 20.0},
        2: {"team.pts": 30.0, "team.allowed": 10.0},
        3: {"team.pts": 20.0, "team.allowed": 30.0},
    }
    # The defense weighs a little more, so by rank team 2 (best defense) wins.
    graph = [offense(), defense(), final((0, 1), (1, 1.1))]
    by_score = score_stages(runaway, graph)
    by_rank = score_stages(runaway, graph, stage_pass=StagePass.RANK)
    assert order(by_score)[0] == 1  # the huge offense dominates z-scores
    assert order(by_rank)[0] == 2


def test_formula_stage_and_chained_stages() -> None:
    """A formula stage feeds a combine stage, which feeds another."""
    margin = StageSpec("Margin", formula=parse_formula("team.pts - team.allowed"))
    graph = [
        offense(),
        defense(),
        final((0, 1), (1, 1), name="Both"),
        margin,
        final((2, 1), (3, 1), name="Everything"),
    ]
    result = score_stages(MATRIX, graph)
    assert [s.name for s in result.stages] == [
        "Offense",
        "Defense",
        "Both",
        "Margin",
        "Everything",
    ]
    assert [s.kind for s in result.stages] == [
        "stats",
        "stats",
        "combine",
        "formula",
        "combine",
    ]
    assert order(result)[0] == 2  # margin 20, -20... team 2 leads margin and combined
    assert set(result.weights) == {"stage:2", "stage:3"}


def test_a_stage_without_spread_counts_as_zero() -> None:
    """Equal values have no z-score, so every team gets 0 from that stage."""
    flat = {team: {**row, "team.pts": 5.0} for team, row in MATRIX.items()}
    result = score_stages(flat, [offense(), defense(), final((0, 1), (1, 1))])
    assert order(result) == [2, 3, 1]
    assert result.scores[0].composite == pytest.approx(ROOT / 2)


def _with_hole() -> dict[int, dict[str, float | None]]:
    """Return the matrix with team 3's points allowed missing."""
    return {**MATRIX, 3: {"team.pts": 20.0, "team.allowed": None}}


@pytest.mark.parametrize(
    ("policy", "ranked", "imputed"),
    [
        (MissingPolicy.EXCLUDE, [2, 1], False),
        (MissingPolicy.AVERAGE, [2, 1, 3], True),
        (MissingPolicy.WORST, [2, 1, 3], True),
    ],
)
def test_missing_values_follow_the_policy(
    policy: MissingPolicy, ranked: list[int], imputed: bool
) -> None:
    """A team a stage cannot score is left out or filled in, and says so."""
    # The defense stage excludes team 3 itself; the combine stage then applies the policy.
    options = ScoringOptions(missing_policy=policy)
    result = score_stages(
        _with_hole(), [offense(), defense(), final((0, 1), (1, 1))], options
    )
    assert order(result) == ranked
    last = {s.team_id: s for s in result.scores}
    if imputed:
        assert last[3].imputed == ("stage:1",)
    else:
        assert 3 in result.excluded
        assert 3 not in last


def test_worst_policy_ranks_a_missing_team_below_a_filled_in_average() -> None:
    """``worst`` fills the lowest z-score, ``average`` fills zero."""
    graph = [offense(), defense(), final((0, 1), (1, 1))]
    worst = score_stages(
        _with_hole(), graph, ScoringOptions(missing_policy=MissingPolicy.WORST)
    )
    average = score_stages(
        _with_hole(), graph, ScoringOptions(missing_policy=MissingPolicy.AVERAGE)
    )
    team3_worst = next(s for s in worst.scores if s.team_id == 3).composite
    team3_average = next(s for s in average.scores if s.team_id == 3).composite
    assert team3_worst < team3_average


def test_rank_mode_places_a_missing_team_below_the_list() -> None:
    """Under ``average`` or ``worst`` a team a stage skipped ranks just below it."""
    result = score_stages(
        _with_hole(),
        [offense(), defense(), final((0, 1), (1, 1))],
        ScoringOptions(missing_policy=MissingPolicy.WORST),
        StagePass.RANK,
    )
    last = {s.team_id: s for s in result.scores}
    assert last[3].imputed == ("stage:1",)
    # Offense rank 3, defense placeholder rank 3 (two teams ranked there).
    assert last[3].composite == pytest.approx(4 - 3.0)


def test_stage_summaries_list_the_best_teams() -> None:
    """Every stage reports how many teams it scored and its top teams."""
    result = score_stages(MATRIX, [offense(), defense(), final((0, 1), (1, 1))])
    first = result.stages[0]
    assert first.count == 3
    assert [team for team, _ in first.top] == [1, 2, 3]
    assert result.stages[1].top[0][0] == 2


def test_raw_stats_get_an_opponent_warning() -> None:
    """A stage that reads nothing opponent-adjusted is named; adjusted stats clear it."""
    specs = [offense(), defense(), final((0, 1), (1, 1))]
    assert neutrality_warnings(specs) == [
        "Offense reads raw stats that are not adjusted for opponent strength.",
        "Defense reads raw stats that are not adjusted for opponent strength.",
    ]
    adjusted = StageSpec(
        "Offense",
        components=(
            ScoringComponent("team.pts", 1),
            ScoringComponent("team.strength_of_schedule", 1),
        ),
    )
    assert neutrality_warnings([adjusted, defense(), specs[2]]) == [
        "Defense reads raw stats that are not adjusted for opponent strength."
    ]


def test_all_stat_keys_lists_each_once() -> None:
    """The matrix needs every stat any stage reads, once."""
    graph = [offense(), offense(), defense(), final((0, 1), (2, 1))]
    assert all_stat_keys(graph) == ["team.pts", "team.allowed"]


def test_valid_graph_has_no_problems() -> None:
    """The offense and defense example is sound."""
    assert validate_graph([offense(), defense(), final((0, 1), (1, 1))]) == []


@pytest.mark.parametrize(
    ("specs", "message"),
    [
        ([offense()], "at least two stages"),
        ([offense(), defense()], "must combine"),
        ([offense(), defense(), final((0, 1))], "feeds no later stage"),
        ([offense(), final((0, 1), (1, 1))], "only combine stages that come before"),
        ([offense(), final((1, 1))], "only combine stages that come before"),
        ([offense(), final((0, 1), (0, 2))], "same stage twice"),
        ([offense(), final((0, 0))], "weights must be above 0"),
        ([offense(), StageSpec("")], "name"),
        ([offense(), StageSpec("Offense", inputs=((0, 1),))], "different"),
        ([offense(), StageSpec("Empty")], "exactly one"),
        (
            [
                offense(),
                StageSpec(
                    "Both",
                    formula=parse_formula("team.pts"),
                    components=(ScoringComponent("team.pts", 1),),
                ),
                final((0, 1), (1, 1)),
            ],
            "exactly one",
        ),
    ],
)
def test_bad_graphs_are_rejected(specs: list[StageSpec], message: str) -> None:
    """Cycles (forward and self references), orphans, empties and duplicates are named."""
    assert any(message in problem for problem in validate_graph(specs))


def test_chain_depth_is_limited() -> None:
    """Three levels are fine; a fourth is refused."""
    base = [offense(), defense()]
    three = [*base, final((0, 1), (1, 1), name="L2"), final((2, 1), (0, 1), name="L3")]
    # L2 is depth 2 and L3 is depth 3.
    assert validate_graph(three) == []
    four = [*three, final((3, 1), (1, 1), name="L4")]
    assert any(f"at most {MAX_DEPTH} deep" in p for p in validate_graph(four))


def test_stage_count_is_limited() -> None:
    """More than the maximum number of stages is refused."""
    leaves = [
        StageSpec(f"S{i}", components=(ScoringComponent("team.pts", 1),))
        for i in range(MAX_STAGES)
    ]
    problems = validate_graph([*leaves, final(*[(i, 1.0) for i in range(MAX_STAGES)])])
    assert any(f"at most {MAX_STAGES} stages" in p for p in problems)


def test_score_stages_refuses_an_invalid_graph() -> None:
    """The engine raises rather than scoring a graph with a forward reference."""
    with pytest.raises(ValueError, match="before it"):
        score_stages(MATRIX, [offense(), final((1, 1)), defense()])
