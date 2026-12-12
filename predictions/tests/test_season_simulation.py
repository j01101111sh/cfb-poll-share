"""Tests for the pure rest-of-season simulation (#502, ADR 0012)."""

import pytest

from predictions.services.season_simulation import SimGame, SimTeam, simulate


def _team(
    team_id: int, wins: int = 0, losses: int = 0, conference: int | None = 1
) -> SimTeam:
    """Build a team with a record and no conference games played."""
    return SimTeam(team_id, conference, wins, losses, 0, 0)


def test_same_seed_gives_the_same_result() -> None:
    """A seeded run is reproducible and a different seed is not identical."""
    teams = [_team(1), _team(2)]
    games = [SimGame(1, 2, 0.6, True)] * 5
    first = simulate(teams, games, runs=500, seed=7)
    assert first == simulate(teams, games, runs=500, seed=7)
    assert first != simulate(teams, games, runs=500, seed=8)


def test_certain_games_give_exact_odds() -> None:
    """A probability of one or zero decides the game every run."""
    teams = [_team(1, wins=5), _team(2, wins=5)]
    games = [SimGame(1, 3, 1.0, False), SimGame(4, 2, 1.0, False)]
    result = simulate(teams, games, runs=50)
    one, two = result.teams
    assert one.expected_wins == 6.0
    assert one.bowl_probability == 1.0
    assert two.expected_wins == 5.0
    assert two.bowl_probability == 0.0


def test_undefeated_odds_match_the_math() -> None:
    """Two coin flips make a perfect season a quarter of the time."""
    teams = [_team(1)]
    games = [SimGame(1, 9, 0.5, False), SimGame(1, 8, 0.5, False)]
    [odds] = simulate(teams, games, runs=20000).teams
    assert odds.undefeated_probability == pytest.approx(0.25, abs=0.02)
    assert odds.expected_wins == pytest.approx(1.0, abs=0.03)


def test_a_loss_already_taken_rules_out_undefeated() -> None:
    """A team with a loss has zero undefeated odds, not None."""
    [odds] = simulate([_team(1, losses=1)], [SimGame(1, 9, 1.0, False)], runs=10).teams
    assert odds.undefeated_probability == 0.0


def test_unmodeled_games_are_counted_not_guessed() -> None:
    """A game with no probability adds no wins and hides undefeated odds."""
    games = [SimGame(1, 2, None, False), SimGame(1, 2, 1.0, False)]
    result = simulate([_team(1), _team(2)], games, runs=10)
    one, two = result.teams
    assert result.games_unmodeled == 1
    assert result.games_simulated == 1
    assert one.games_unmodeled == 1
    assert one.undefeated_probability is None
    assert one.expected_wins == 1.0
    assert two.games_remaining == 2


def test_conference_race_splits_ties_and_follows_results() -> None:
    """The best conference record wins the race, and co-leaders share it."""
    teams = [_team(1), _team(2), _team(3, conference=2)]
    sure = simulate(teams, [SimGame(1, 2, 1.0, True)], runs=10)
    assert sure.teams[0].conference_title_probability == 1.0
    assert sure.teams[1].conference_title_probability == 0.0
    # Team 3 is alone in its conference, so it always leads it.
    assert sure.teams[2].conference_title_probability == 1.0
    tied = simulate(teams, [], runs=10)
    assert tied.teams[0].conference_title_probability == 0.5


def test_team_without_a_conference_has_no_race_odds() -> None:
    """An independent has no conference race."""
    [odds] = simulate([_team(1, conference=None)], [], runs=5).teams
    assert odds.conference_title_probability is None


def test_outside_opponent_is_simulated_but_not_tracked() -> None:
    """A game against a team with no record still counts for the tracked side."""
    result = simulate([_team(1)], [SimGame(1, 99, 1.0, False)], runs=5)
    assert [t.team_id for t in result.teams] == [1]
    assert result.teams[0].expected_wins == 1.0
    assert result.teams[0].games_unmodeled == 0


def test_zero_runs_is_rejected() -> None:
    """At least one run is needed."""
    with pytest.raises(ValueError, match="runs"):
        simulate([], [], runs=0)
