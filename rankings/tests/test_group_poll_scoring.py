"""Tests for AP-style scoring of ballots: points, first-place votes, tie-breaks."""

import pytest

from rankings.services.group_poll_scoring import points_for, tally


def test_points_follow_the_25_to_1_ladder() -> None:
    """First place is worth 25 and 25th is worth 1; anything else is rejected."""
    assert points_for(1) == 25
    assert points_for(25) == 1
    for bad in (0, 26):
        with pytest.raises(ValueError, match="1 to 25"):
            points_for(bad)


def test_points_first_place_votes_and_spread() -> None:
    """Totals are summed over ballots, with first-place votes and the high-low spread."""
    result = tally([{1: 1, 2: 2}, {2: 1, 1: 4}, {1: 1, 3: 25}])
    by_key = {t.key: t for t in result}
    assert [t.key for t in result] == [1, 2, 3]
    assert (by_key[1].points, by_key[1].first_place_votes) == (25 + 22 + 25, 2)
    assert (by_key[1].voters, by_key[1].high, by_key[1].low) == (3, 1, 4)
    assert by_key[3].points == 1
    assert [t.rank for t in result] == [1, 2, 3]


def test_tie_on_points_goes_to_more_first_place_votes() -> None:
    """Equal points: the team with a first-place vote wins."""
    # Team 1: 25 + 1 = 26 with a first. Team 2: 24 + 2... use ranks 2 and 24.
    result = tally([{1: 1, 2: 2}, {1: 25, 2: 24}])
    # Team 1: 25 + 1 = 26. Team 2: 24 + 2 = 26.
    assert [t.points for t in result] == [26, 26]
    assert [t.key for t in result] == [1, 2]


def test_tie_on_points_and_firsts_goes_to_more_ballots() -> None:
    """Equal points and first-place votes: the team on more ballots wins."""
    # Team 1: 13 points over two ballots (7 + 6). Team 2: 13 on one ballot.
    result = tally([{1: 19, 2: 13}, {1: 20}])
    assert [t.points for t in result] == [13, 13]
    assert [t.key for t in result] == [1, 2]
    # Team 2 would win on name alone, so ballots really decided it.
    assert [t.key for t in tally([{1: 19, 2: 13}, {1: 20}], {1: "Z", 2: "A"})] == [1, 2]


def test_final_ties_break_by_name_then_key() -> None:
    """Identical totals fall back to the name, then the key."""
    ballots = [{1: 2, 2: 2}]
    assert [t.key for t in tally(ballots, {1: "B", 2: "A"})] == [2, 1]
    assert [t.key for t in tally(ballots)] == [1, 2]


def test_empty_ballots_give_an_empty_poll() -> None:
    """No ballots, no teams."""
    assert tally([]) == []
    assert tally([{}]) == []
