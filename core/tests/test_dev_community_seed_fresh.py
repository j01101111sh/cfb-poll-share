"""Tests for the demo community seed that start from an empty warehouse.

These cannot share the seeded database that ``test_dev_community_seed.py``
builds once per module, so they live in their own module.
"""

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from pytest_django.fixtures import Settings

from accounts.models import User
from core.services.dev_community.demo_schedule import ID_BASE
from core.services.dev_community.demo_season import (
    NoDemoSeasonError,
    pick_season,
)
from stats.models import Game, TeamGameStat
from stats.services import sync_teams as teams_module
from stats.services.seed_game_efficiency import KEYS
from stats.tests.factories import GameFactory

pytestmark = [pytest.mark.django_db, pytest.mark.slow]


@pytest.fixture(autouse=True)
def logo_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace logo downloads (a network call) with a no-op."""
    monkeypatch.setattr(teams_module, "download_logo", lambda team, url: None)


def test_seed_dev_data_adds_the_community_unless_opted_out() -> None:
    """The default run makes demo users; --no-community leaves them out."""
    call_command("seed_dev_data", "--no-community", stdout=StringIO())
    assert not User.objects.filter(username="demo-ava").exists()
    out = StringIO()
    call_command("seed_dev_community", stdout=out)
    assert User.objects.filter(username="demo-ava").exists()
    assert "No CFBD calls made" in out.getvalue()


def test_the_community_command_needs_warehouse_data() -> None:
    """With no finished games the command stops and says to seed first."""
    with pytest.raises(CommandError, match="seed_dev_data"):
        call_command("seed_dev_community", stdout=StringIO())
    with pytest.raises(NoDemoSeasonError):
        pick_season()


def test_the_demo_schedule_is_skipped_for_a_full_season(settings: Settings) -> None:
    """A season that already has many finished games gets no demo games."""
    settings.SETTINGS_MODULE = "config.settings.test"
    call_command("seed_dev_data", "--no-community", stdout=StringIO())
    season = pick_season()
    GameFactory.create_batch(
        45, season_id=season.year, completed=True, home_points=3, away_points=1
    )
    call_command("seed_dev_community", stdout=StringIO())
    assert not Game.objects.filter(cfbd_id__gte=ID_BASE).exists()


def test_demo_games_can_be_switched_off(settings: Settings) -> None:
    """--no-demo-games builds the community on the sample as it is."""
    settings.SETTINGS_MODULE = "config.settings.test"
    call_command("seed_dev_data", "--no-demo-games", stdout=StringIO())
    assert User.objects.filter(username="demo-ava").exists()
    assert not Game.objects.filter(cfbd_id__gte=ID_BASE).exists()
    assert Game.objects.count() == 9


def test_plain_seed_gives_every_finished_game_efficiency_counts() -> None:
    """The default seed covers the demo games; seeding again or opting out changes it."""
    call_command("seed_dev_data", stdout=StringIO())
    finished = Game.objects.filter(completed=True)
    assert finished.filter(cfbd_id__gte=ID_BASE).exists()
    for game in finished:
        keys = TeamGameStat.objects.filter(
            game=game, stat_definition__key__in=KEYS
        ).values_list("stat_definition__key", flat=True)
        assert set(keys) == set(KEYS)
    before = TeamGameStat.objects.count()
    call_command("seed_dev_data", "--force", stdout=StringIO())
    assert TeamGameStat.objects.count() == before


def test_efficiency_seed_can_be_switched_off() -> None:
    """--no-efficiency leaves the three counts out."""
    call_command("seed_dev_data", "--no-efficiency", stdout=StringIO())
    assert not TeamGameStat.objects.filter(stat_definition__key__in=KEYS).exists()
