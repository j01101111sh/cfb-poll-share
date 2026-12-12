"""Tests for per-game estimates from frozen ratings."""

from datetime import timedelta

import pytest

from predictions.services.game_estimates import estimate_games
from predictions.tests.support_locks import KICKOFF, upcoming, world

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


def test_stronger_home_team_is_favored_and_neutral_site_removes_hfa() -> None:
    """Alpha beats Bravo at home; a neutral site lowers the margin by the HFA."""
    fixture, model = world()
    home = upcoming(fixture)
    neutral = upcoming(fixture, neutral_site=True)
    estimates = estimate_games(
        model, 2031, [home, neutral], KICKOFF - timedelta(days=1)
    )
    a, b = estimates[home.pk], estimates[neutral.pk]
    assert a is not None
    assert b is not None
    assert a.home_win_probability > 0.5
    assert a.margin - b.margin == pytest.approx(model.hfa_points)


def test_unscored_side_gives_no_estimate() -> None:
    """Before any game is played nobody is scored, so no estimate is made."""
    fixture, model = world()
    game = upcoming(fixture)
    estimates = estimate_games(model, 2031, [game], KICKOFF - timedelta(weeks=3))
    assert estimates == {game.pk: None}
