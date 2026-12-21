"""Tests for the synthetic efficiency counts in the dev seed."""

import pytest

from stats.models import StatDefinition, TeamGameStat
from stats.services.seed_game_efficiency import KEYS, seed_game_efficiency
from stats.tests.factories import GameFactory

pytestmark = pytest.mark.django_db


def test_completed_games_get_all_three_counts_and_a_rerun_changes_nothing() -> None:
    """Both teams of a finished game get the three counts; running twice adds none."""
    done = GameFactory(completed=True)
    GameFactory(completed=False)
    assert seed_game_efficiency() == 6
    assert set(
        TeamGameStat.objects.filter(game=done).values_list(
            "stat_definition__key", flat=True
        )
    ) == set(KEYS)
    assert TeamGameStat.objects.count() == 6
    assert seed_game_efficiency() == 0
    assert TeamGameStat.objects.count() == 6


def test_a_game_with_real_counts_is_left_alone() -> None:
    """A game that already has one count keeps exactly what it has."""
    game = GameFactory(completed=True)
    seed_game_efficiency()
    TeamGameStat.objects.filter(game=game).delete()
    plays = StatDefinition.objects.get(key="team.off_plays")
    TeamGameStat.objects.create(
        game=game, team_season=game.home_team_season, stat_definition=plays, value=71.0
    )
    assert seed_game_efficiency() == 0
    assert list(
        TeamGameStat.objects.filter(game=game).values_list("value", flat=True)
    ) == [71.0]
