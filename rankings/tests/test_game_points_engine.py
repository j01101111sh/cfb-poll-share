"""Tests for the pure game-points engine: each rule kind, sums, averages, ties."""

import pytest

from rankings.models import Aggregation, Comparison, RuleKind
from rankings.services.game_points import (
    RuleSpec,
    TeamGame,
    rule_applies,
    rule_key,
    score_game_points,
    standardize,
)

YARDS = "team.total_yards"


def _game(
    team: int,
    mine: int,
    theirs: int,
    yards: float | None = None,
    opp: float | None = None,
) -> TeamGame:
    """Build one team's side of a game with optional yardage on both sides."""
    return TeamGame(
        team_id=team,
        points_for=mine,
        points_against=theirs,
        stats={} if yards is None else {YARDS: yards},
        opponent_stats={} if opp is None else {YARDS: opp},
    )


WIN = RuleSpec(RuleKind.WIN, 3.0)
LOSS = RuleSpec(RuleKind.LOSS, -1.0)
BIG_DAY = RuleSpec(
    RuleKind.STAT_THRESHOLD,
    1.0,
    stat_key=YARDS,
    stat_label="Total yards",
    comparison=Comparison.AT_LEAST,
    threshold=400,
)
STINGY = RuleSpec(
    RuleKind.STAT_THRESHOLD,
    2.0,
    stat_key=YARDS,
    comparison=Comparison.AT_MOST,
    threshold=200,
)
MORE_YARDS = RuleSpec(
    RuleKind.STAT_VS_OPPONENT,
    2.0,
    stat_key=YARDS,
    comparison=Comparison.MORE,
)
FEWER_YARDS = RuleSpec(
    RuleKind.STAT_VS_OPPONENT,
    2.0,
    stat_key=YARDS,
    comparison=Comparison.FEWER,
)
BLOWOUT = RuleSpec(RuleKind.MARGIN_BAND, 4.0, margin_min=21)
CLOSE = RuleSpec(RuleKind.MARGIN_BAND, 1.0, margin_min=-7, margin_max=7)


@pytest.mark.parametrize(
    ("rule", "game", "expected"),
    [
        (WIN, _game(1, 24, 10), True),
        (WIN, _game(1, 10, 24), False),
        (WIN, _game(1, 10, 10), False),
        (LOSS, _game(1, 10, 24), True),
        (LOSS, _game(1, 24, 10), False),
        (BIG_DAY, _game(1, 0, 0, yards=400), True),
        (BIG_DAY, _game(1, 0, 0, yards=399), False),
        (BIG_DAY, _game(1, 0, 0), False),
        (STINGY, _game(1, 0, 0, yards=200), True),
        (STINGY, _game(1, 0, 0, yards=201), False),
        (MORE_YARDS, _game(1, 0, 0, yards=300, opp=299), True),
        (MORE_YARDS, _game(1, 0, 0, yards=300, opp=300), False),
        (MORE_YARDS, _game(1, 0, 0, yards=300), False),
        (FEWER_YARDS, _game(1, 0, 0, yards=100, opp=101), True),
        (FEWER_YARDS, _game(1, 0, 0, yards=101, opp=100), False),
        (FEWER_YARDS, _game(1, 0, 0, opp=100), False),
        (BLOWOUT, _game(1, 31, 10), True),
        (BLOWOUT, _game(1, 30, 10), False),
        (CLOSE, _game(1, 17, 10), False),
        (CLOSE, _game(1, 16, 10), True),
        (CLOSE, _game(1, 10, 17), True),
        (CLOSE, _game(1, 10, 18), False),
    ],
)
def test_each_rule_kind(rule: RuleSpec, game: TeamGame, expected: bool) -> None:
    """Every rule kind fires exactly on its boundary, and not on missing data."""
    assert rule_applies(rule, game) is expected


def test_rule_descriptions() -> None:
    """Rules read back as plain words."""
    assert WIN.description == "Win the game"
    assert LOSS.description == "Lose the game"
    assert BIG_DAY.description == "Total yards at least 400"
    assert STINGY.description == "team.total_yards at most 200"
    assert MORE_YARDS.description == "More team.total_yards than the opponent"
    assert BLOWOUT.description == "Margin 21 or more"
    assert CLOSE.description == "Margin -7 to under 7"
    assert RuleSpec(RuleKind.MARGIN_BAND, 1.0, margin_max=0).description == (
        "Margin under 0"
    )


def test_total_and_average() -> None:
    """A team's score is the sum, or the average over the games it played."""
    games = [_game(1, 30, 10), _game(1, 10, 20), _game(2, 40, 0)]
    total = score_game_points(games, [WIN, LOSS], Aggregation.TOTAL)
    average = score_game_points(games, [WIN, LOSS], Aggregation.PER_GAME)
    assert {s.team_id: s.composite for s in total.scores} == {1: 2.0, 2: 3.0}
    assert {s.team_id: s.composite for s in average.scores} == {1: 1.0, 2: 3.0}
    # Contributions say which rule earned the points and add up to the composite.
    first = next(s for s in total.scores if s.team_id == 1)
    assert first.contributions == {rule_key(0): 3.0, rule_key(1): -1.0}


def test_unequal_games_favor_average() -> None:
    """A team with a bye or an unplayed game is not behind in an average."""
    games = [_game(1, 30, 10), _game(1, 30, 10), _game(2, 30, 10)]
    total = score_game_points(games, [WIN], Aggregation.TOTAL)
    average = score_game_points(games, [WIN], Aggregation.PER_GAME)
    assert [s.team_id for s in total.scores] == [1, 2]
    assert [s.rank for s in average.scores] == [1, 1]  # tied, same average


def test_ranks_ties_and_order() -> None:
    """Teams sort best first and ties share a competition rank."""
    games = [_game(1, 10, 0), _game(2, 10, 0), _game(3, 0, 10)]
    result = score_game_points(games, [WIN], Aggregation.TOTAL)
    assert [(s.team_id, s.rank) for s in result.scores] == [(1, 1), (2, 1), (3, 3)]


def test_weights_are_shares_of_points_handed_out() -> None:
    """Rule weights are each rule's share of the absolute points awarded."""
    games = [_game(1, 30, 10), _game(2, 10, 30)]
    result = score_game_points(games, [WIN, LOSS], Aggregation.TOTAL)
    assert result.weights[rule_key(0)] == pytest.approx(0.75)
    assert result.weights[rule_key(1)] == pytest.approx(0.25)


def test_no_games_gives_no_teams() -> None:
    """With no games nobody is ranked."""
    result = score_game_points([], [WIN], Aggregation.PER_GAME)
    assert result.scores == ()


def test_standardize_gives_z_scores_that_keep_summing() -> None:
    """Standardized composites have mean 0 and spread 1; parts still add up."""
    games = [_game(1, 30, 10), _game(2, 10, 30), _game(3, 30, 10), _game(3, 0, 5)]
    result = standardize(score_game_points(games, [WIN, LOSS], Aggregation.TOTAL))
    composites = [s.composite for s in result.scores]
    assert sum(composites) == pytest.approx(0, abs=1e-9)
    assert sum(c * c for c in composites) / len(composites) == pytest.approx(1)
    for score in result.scores:
        assert sum(score.contributions.values()) == pytest.approx(score.composite)


def test_standardize_without_spread_is_zero() -> None:
    """Identical teams (or a single team) standardize to zero, never divide by zero."""
    same = score_game_points([_game(1, 3, 0), _game(2, 3, 0)], [WIN], "total")
    assert {s.composite for s in standardize(same).scores} == {0.0}
    alone = score_game_points([_game(1, 3, 0)], [WIN], "total")
    assert [s.composite for s in standardize(alone).scores] == [0.0]
