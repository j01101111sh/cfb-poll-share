"""Opponent-adjusted stats in rankings: season to date, as of a week, filters."""

from datetime import UTC, datetime, timedelta

import pytest

from rankings.services.as_of import build_as_of_matrix, is_available
from rankings.services.compute import build_matrix
from rankings.tests.support_results import SEASON, build_ranking
from stats.services.opponent_adjusted import ADJUSTED_KEYS, required_inputs
from stats.tests.factories import GameFactory

pytestmark = pytest.mark.django_db

FIRST = datetime(2025, 9, 1, 19, 0, tzinfo=UTC)
KEY = "team.adj_points_for"


def test_available_as_of_a_week_but_not_with_a_game_filter() -> None:
    """They can be rewound, but not narrowed to FBS-only or last N games.

    Stats built on plays also need efficiency counts to have been synced.
    """
    needs_plays = {k for k in ADJUSTED_KEYS if "team.off_plays" in required_inputs(k)}
    assert len(needs_plays) == 6
    assert all(is_available(key) for key in ADJUSTED_KEYS - needs_plays)
    assert not any(is_available(key) for key in needs_plays)
    assert not any(is_available(key, filtered=True) for key in ADJUSTED_KEYS)


def test_no_lookahead_in_the_as_of_matrix() -> None:
    """Games at or after the cutoff never change an as-of ranking's input."""
    fixture = build_ranking()
    alpha, bravo = fixture.teams["Alpha"], fixture.teams["Bravo"]
    cutoff = FIRST + timedelta(days=14)

    def play(home_points: int, when: datetime) -> None:
        """Play Alpha at home against Bravo."""
        GameFactory.create(
            season_id=SEASON,
            home_team_season=alpha,
            away_team_season=bravo,
            home_points=home_points,
            away_points=0,
            completed=True,
            start_date=when,
        )

    play(10, FIRST)
    before, _ = build_as_of_matrix(fixture.config, SEASON, [KEY], cutoff)
    play(0, cutoff)
    play(77, cutoff + timedelta(days=60))
    after, _ = build_as_of_matrix(fixture.config, SEASON, [KEY], cutoff)
    assert after == before
    top, bottom = before[alpha.team_id][KEY], before[bravo.team_id][KEY]
    assert top is not None
    assert bottom is not None
    assert top > bottom


def test_season_to_date_matrix_reads_the_stat() -> None:
    """The season-to-date builder hands the stat to a ranking."""
    fixture = build_ranking()
    GameFactory.create(
        season_id=SEASON,
        home_team_season=fixture.teams["Alpha"],
        away_team_season=fixture.teams["Bravo"],
        home_points=35,
        away_points=3,
        completed=True,
        start_date=FIRST,
    )
    matrix = build_matrix(fixture.config, SEASON, [KEY])
    top = matrix[fixture.teams["Alpha"].team_id][KEY]
    bottom = matrix[fixture.teams["Bravo"].team_id][KEY]
    assert top is not None
    assert bottom is not None
    assert top > bottom
