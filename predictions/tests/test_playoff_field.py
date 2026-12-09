"""Tests for entering the playoff field by hand and the what-if (E14-20)."""

from collections.abc import Mapping
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied

from accounts.tests.factories import UserFactory
from core.tests.support.clock import frozen_clock
from predictions.exceptions import BracketError
from predictions.models import PlayoffField, PlayoffSeed
from predictions.services.playoff_field import save_field, whatif_field
from predictions.tests.support_brackets import LOCK_AT, NOW, build_world
from rankings.tests.support_results import SEASON
from stats.models import TeamSeason
from stats.tests.factories import SeasonFactory, TeamSeasonFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


def _seeds(world_teams: Mapping[int, TeamSeason]) -> dict[int, int]:
    """Return ``{seed: team season id}``."""
    return {seed: team.pk for seed, team in world_teams.items()}


def test_staff_can_create_a_field_and_replace_it() -> None:
    """Saving twice replaces the seeds and the kickoff."""
    world = build_world()
    PlayoffField.objects.all().delete()
    staff = UserFactory.create(staff=True)
    seeds = _seeds(world.teams)
    field = save_field(staff, SEASON, "cfp-12", seeds, LOCK_AT, now=NOW)
    assert PlayoffSeed.objects.filter(field=field).count() == 12
    swapped = {**seeds, 1: seeds[2], 2: seeds[1]}
    again = save_field(
        staff, SEASON, "cfp-12", swapped, LOCK_AT + timedelta(hours=1), now=NOW
    )
    assert again.pk == field.pk
    assert again.lock_at == LOCK_AT + timedelta(hours=1)
    assert {
        s.seed: s.team_season_id for s in PlayoffSeed.objects.filter(field=again)
    } == swapped


def test_only_staff_may_save_a_field() -> None:
    """A member and the anonymous user are refused."""
    world = build_world()
    PlayoffField.objects.all().delete()
    with pytest.raises(PermissionDenied):
        save_field(
            UserFactory.create(),
            SEASON,
            "cfp-12",
            _seeds(world.teams),
            LOCK_AT,
            now=NOW,
        )
    with pytest.raises(PermissionDenied):
        save_field(None, SEASON, "cfp-12", _seeds(world.teams), LOCK_AT, now=NOW)


@pytest.mark.parametrize(
    "problem", ["missing", "duplicate", "foreign", "past", "format", "season"]
)
def test_bad_fields_are_refused(problem: str) -> None:
    """Every kind of incomplete or wrong field raises and stores nothing."""
    world = build_world()
    PlayoffField.objects.all().delete()
    staff = UserFactory.create(staff=True)
    seeds = _seeds(world.teams)
    season, fmt, lock = SEASON, "cfp-12", LOCK_AT
    if problem == "missing":
        del seeds[12]
    elif problem == "duplicate":
        seeds[12] = seeds[11]
    elif problem == "foreign":
        other = SeasonFactory.create(year=SEASON + 1)
        seeds[12] = TeamSeasonFactory.create(season=other).pk
    elif problem == "past":
        lock = NOW - timedelta(days=1)
    elif problem == "format":
        fmt = "cfp-99"
    else:
        season = 1999
    with pytest.raises(BracketError):
        save_field(staff, season, fmt, seeds, lock, now=NOW)
    assert not PlayoffField.objects.exists()


def test_the_field_is_frozen_after_its_first_kickoff() -> None:
    """Once the kickoff has passed, the field cannot change."""
    world = build_world()
    staff = UserFactory.create(staff=True)
    with pytest.raises(BracketError, match="locked"):
        save_field(
            staff,
            SEASON,
            "cfp-12",
            _seeds(world.teams),
            LOCK_AT + timedelta(days=30),
            now=LOCK_AT + timedelta(days=1),
        )


def test_whatif_sets_a_ranking_beside_the_real_field() -> None:
    """The ranking's top 12 are seeded in order and compared seed by seed."""
    world = build_world()
    with frozen_clock():
        rows = whatif_field(world.fixture.config, world.field)
    assert [row.seed for row in rows] == list(range(1, 13))
    assert all(row.field_team for row in rows)
    # The fixture ranking only knows Alpha, Bravo and Charlie, not the field.
    assert not any(row.same for row in rows)


def test_whatif_refuses_a_ranking_for_another_season() -> None:
    """A ranking of a different season cannot seed this field."""
    world = build_world()
    world.field.season_id = 1999
    with pytest.raises(BracketError):
        whatif_field(world.fixture.config, world.field)
