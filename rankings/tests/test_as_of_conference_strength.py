"""Conference strength in as-of-week rankings: availability and no lookahead."""

from datetime import UTC, datetime, timedelta

import pytest

from rankings.services.as_of import build_as_of_matrix, is_available
from rankings.tests.support_results import SEASON, build_ranking
from stats.services.conference_strength import CONFERENCE_STRENGTH_KEY
from stats.tests.factories import GameFactory

pytestmark = pytest.mark.django_db

# Past kickoffs: a game only counts once it has kicked off.
FIRST = datetime(2025, 9, 1, 19, 0, tzinfo=UTC)


def test_available_as_of_a_week() -> None:
    """Unlike other game-result stats it can be rewound."""
    assert is_available(CONFERENCE_STRENGTH_KEY)


def test_no_lookahead_game_at_or_after_cutoff_changes_nothing() -> None:
    """Only games before the cutoff feed the stat; later ones are never read."""
    fixture = build_ranking()
    alpha, bravo = fixture.teams["Alpha"], fixture.teams["Bravo"]
    cutoff = FIRST + timedelta(days=14)

    def play(home_points: int, when: datetime) -> None:
        """Play Alpha at home against Bravo, who is in another conference."""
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
    before, _ = build_as_of_matrix(
        fixture.config, SEASON, [CONFERENCE_STRENGTH_KEY], cutoff
    )
    play(0, cutoff)  # Alpha would lose a game at the cutoff
    play(0, cutoff + timedelta(days=60))
    after, _ = build_as_of_matrix(
        fixture.config, SEASON, [CONFERENCE_STRENGTH_KEY], cutoff
    )
    assert after == before
    assert before[alpha.team_id][CONFERENCE_STRENGTH_KEY] == 1.0
    assert before[bravo.team_id][CONFERENCE_STRENGTH_KEY] == 0.0
