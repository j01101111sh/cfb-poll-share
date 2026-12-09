"""Tests for making, locking and protecting a model's bracket (E14-20)."""

from datetime import datetime, timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction

from accounts.tests.factories import UserFactory
from predictions.exceptions import BracketError
from predictions.models import Bracket, BracketPick, PlayoffSeed
from predictions.services.bracket_build import (
    create_bracket,
    plan_bracket,
    preview_bracket,
)
from predictions.services.margin import default_parameters
from predictions.services.team_scores import normalization_of
from predictions.tests.support_brackets import (
    LOCK_AT,
    NOW,
    BracketWorld,
    build_world,
    playoff_game,
)
from rankings.tests.support_results import SEASON, add_game
from stats.tests.factories import TeamFactory, TeamSeasonFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


def _pick_map(world: BracketWorld, now: datetime = NOW) -> dict[str, int]:
    """Return the planned winners, slot id to seed, for the default model."""
    plan = preview_bracket(world.model, world.field, now=now)
    seed_of = {team.pk: seed for seed, team in world.teams.items()}
    return {pick.slot: seed_of[pick.picked] for pick in plan.picks}


def test_chalk_strengths_pick_the_better_seed_every_game() -> None:
    """When seed order is strength order, every game goes to the better seed."""
    world = build_world()
    winners = _pick_map(world)
    assert winners["r1-5v12"] == 5
    assert winners["r1-8v9"] == 8
    assert winners["r2-1"] == 1
    assert winners["r3-top"] == 1
    assert winners["r4-final"] == 1
    assert len(winners) == 11


def test_an_upset_advances_through_later_rounds() -> None:
    """Seed 12 is the strongest team, so it wins every game it plays."""
    strengths = {seed: 700.0 - 25.0 * seed for seed in range(1, 13)}
    strengths[12] = 2000.0
    world = build_world(strengths)
    plan = preview_bracket(world.model, world.field, now=NOW)
    by_slot = {pick.slot: pick for pick in plan.picks}
    seed_of = {team.pk: seed for seed, team in world.teams.items()}
    assert seed_of[by_slot["r1-5v12"].picked] == 12
    # Round 2 records which earlier pick fed it, and 12 meets seed 4 there.
    quarter = by_slot["r2-4"]
    assert quarter.away_from == "r1-5v12"
    assert quarter.home_from == ""
    assert {quarter.home_seed, quarter.away_seed} == {4, 12}
    assert seed_of[by_slot["r4-final"].picked] == 12


def test_home_is_the_better_seed_and_round_one_has_home_field() -> None:
    """The better seed is home; only the first round gets a home-field bonus."""
    world = build_world()
    plan = preview_bracket(world.model, world.field, now=NOW)
    first = next(pick for pick in plan.picks if pick.slot == "r1-5v12")
    final = next(pick for pick in plan.picks if pick.slot == "r4-final")
    assert (first.home_seed, first.away_seed) == (5, 12)
    assert first.hfa_applied > 0
    assert final.hfa_applied == 0


def test_points_double_each_round() -> None:
    """Each pick carries its round's points from the format."""
    world = build_world()
    plan = preview_bracket(world.model, world.field, now=NOW)
    points = {pick.round: pick.points for pick in plan.picks}
    assert points == {1: 10, 2: 20, 3: 40, 4: 80}


def test_games_after_the_cutoff_cannot_change_a_pick() -> None:
    """No lookahead: a huge result after the bracket moment changes nothing.

    Seed 12 plays a monster game after ``NOW``. A bracket planned at ``NOW``
    must be the same as one planned before that game existed, and a plan made
    after the game must differ, which proves the data would have mattered.
    """
    world = build_world()
    before = _pick_map(world)
    later = NOW + timedelta(days=1)
    add_game(world.fixture, 2, later, {"Seed12": (5000.0, 0.0)})
    assert _pick_map(world, now=NOW) == before
    assert _pick_map(world, now=later + timedelta(hours=1)) != before


def test_a_bracket_stores_the_cutoff_and_the_matchup_sources() -> None:
    """The stored bracket knows its cutoff, format, seeds and every pick."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    assert bracket.cutoff == NOW
    assert bracket.version == 1
    assert bracket.parent is None
    assert bracket.format_snapshot["slug"] == "cfp-12"
    assert bracket.seeds["1"] == world.teams[1].pk
    picks = list(BracketPick.objects.filter(bracket=bracket))
    assert len(picks) == 11
    semi = next(pick for pick in picks if pick.slot == "r3-top")
    assert {semi.home_from, semi.away_from} == {"r2-1", "r2-4"}


def test_creating_a_bracket_locks_the_model_and_stores_its_numbers() -> None:
    """The model locks at its first bracket, and its k and sigma are kept."""
    world = build_world()
    assert not world.model.is_locked
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    world.model.refresh_from_db()
    assert world.model.is_locked
    defaults = default_parameters(normalization_of(world.model), world.model.hfa_points)
    assert bracket.k == defaults.k == world.model.k
    assert bracket.sigma == defaults.sigma == world.model.sigma


def test_preview_stores_nothing_and_does_not_lock_the_model() -> None:
    """A preview writes no rows."""
    world = build_world()
    preview_bracket(world.model, world.field, now=NOW)
    world.model.refresh_from_db()
    assert not world.model.is_locked
    assert not Bracket.objects.exists()


def test_a_bracket_cannot_be_made_at_or_after_the_first_kickoff() -> None:
    """Brackets close at the field's first kickoff."""
    world = build_world()
    with pytest.raises(BracketError, match="locked"):
        create_bracket(world.owner, world.model, world.field, now=LOCK_AT)
    assert not Bracket.objects.exists()


def test_a_slow_run_cannot_lock_after_the_kickoff() -> None:
    """The clock is read again inside the transaction, so a late write is refused."""
    world = build_world()
    with pytest.raises(BracketError):
        create_bracket(
            world.owner,
            world.model,
            world.field,
            now=NOW,
            clock=lambda: LOCK_AT + timedelta(seconds=1),
        )
    assert not Bracket.objects.exists()
    assert not BracketPick.objects.exists()
    world.model.refresh_from_db()
    assert not world.model.is_locked


def test_a_real_playoff_game_that_already_started_closes_brackets() -> None:
    """If the kickoff was entered late, a started playoff game still stops brackets."""
    world = build_world()
    playoff_game(
        world.teams[5],
        world.teams[12],
        start=NOW - timedelta(hours=1),
        home_points=30,
        away_points=10,
    )
    with pytest.raises(BracketError, match="already kicked off"):
        create_bracket(world.owner, world.model, world.field, now=NOW)


def test_playoff_results_never_feed_a_bracket_made_before_them() -> None:
    """Games played in the playoff do not exist for a bracket's scores."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    before = {
        pick.slot: pick.picked_team_season_id
        for pick in BracketPick.objects.filter(bracket=bracket)
    }
    # The field's weakest team wins its first game; the bracket is already locked.
    playoff_game(
        world.teams[5],
        world.teams[12],
        start=LOCK_AT + timedelta(days=1),
        home_points=3,
        away_points=40,
    )
    again = {
        pick.slot: pick.picked_team_season_id
        for pick in BracketPick.objects.filter(bracket=bracket)
    }
    assert again == before


def test_only_the_models_owner_can_make_a_bracket() -> None:
    """Another member, and staff, are refused."""
    world = build_world()
    for user in (UserFactory.create(), UserFactory.create(staff=True)):
        with pytest.raises(PermissionDenied):
            create_bracket(user, world.model, world.field, now=NOW)
    assert not Bracket.objects.exists()


def test_a_team_the_model_cannot_score_stops_the_bracket() -> None:
    """A guess is never made: an unscorable team means no bracket."""
    world = build_world()
    stranger = TeamSeasonFactory.create(
        season_id=SEASON, team=TeamFactory.create(school="Nobody")
    )
    PlayoffSeed.objects.filter(field=world.field, seed=12).update(team_season=stranger)
    with pytest.raises(BracketError, match="Nobody"):
        create_bracket(world.owner, world.model, world.field, now=NOW)
    assert not Bracket.objects.exists()


def test_an_incomplete_field_stops_the_bracket() -> None:
    """All twelve seeds must be entered first."""
    world = build_world(complete=False)
    with pytest.raises(BracketError, match="all 12 seeds"):
        plan_bracket(
            world.model,
            world.field,
            default_parameters(normalization_of(world.model), 2.5),
            now=NOW,
            params_stored=False,
        )


def test_a_retired_model_cannot_make_a_bracket() -> None:
    """Retired models track nothing new."""
    world = build_world()
    world.model.retired_at = NOW
    world.model.save()
    with pytest.raises(BracketError, match="retired"):
        create_bracket(world.owner, world.model, world.field, now=NOW)


def test_a_rebuild_is_the_next_version_with_the_first_as_parent() -> None:
    """The first bracket stays; the second is version 2 and points back."""
    world = build_world()
    first = create_bracket(world.owner, world.model, world.field, now=NOW)
    second = create_bracket(
        world.owner, world.model, world.field, now=NOW + timedelta(hours=1)
    )
    assert (first.version, second.version) == (1, 2)
    assert second.parent == first
    assert first.slug != second.slug
    assert BracketPick.objects.filter(bracket=first).count() == 11


def test_a_field_edit_keeps_its_brackets_seeds() -> None:
    """A bracket keeps its own copy of the field it was made for."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    replacement = TeamSeasonFactory.create(season_id=SEASON)
    PlayoffSeed.objects.filter(field=world.field, seed=1).update(
        team_season=replacement
    )
    bracket.refresh_from_db()
    assert bracket.seeds["1"] == world.teams[1].pk


def test_locked_rows_refuse_changes_in_python() -> None:
    """The model layer refuses to change a pick or a frozen bracket field."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    pick = BracketPick.objects.filter(bracket=bracket).first()
    assert pick is not None
    pick.points = 1
    with pytest.raises(ValueError, match="never changed"):
        pick.save()
    bracket.version = 9
    with pytest.raises(ValueError, match="only change"):
        bracket.save()
    with pytest.raises(ValueError, match="only change"):
        bracket.save(update_fields=["cutoff"])
    bracket.refresh_from_db()
    bracket.name = "Renamed"
    bracket.save(update_fields=["name"])
    assert Bracket.objects.get(pk=bracket.pk).name == "Renamed"


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE predictions_bracketpick SET points = 1",
        "DELETE FROM predictions_bracketpick",
        "UPDATE predictions_bracket SET cutoff = now()",
        "UPDATE predictions_bracket SET format_snapshot = '{}'::jsonb",
        "DELETE FROM predictions_bracket",
    ],
)
def test_the_database_refuses_changes_to_a_locked_bracket(sql: str) -> None:
    """Even a raw query cannot change what was locked."""
    world = build_world()
    create_bracket(world.owner, world.model, world.field, now=NOW)
    with (
        pytest.raises(IntegrityError),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(sql)


def test_the_database_allows_renaming_and_deleting_the_owner() -> None:
    """Name, visibility and a deleted account (owner set null) are still allowed."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    Bracket.objects.filter(pk=bracket.pk).update(
        name="New", visibility="instance_public"
    )
    Bracket.objects.filter(pk=bracket.pk).update(owner=None)
    assert Bracket.objects.get(pk=bracket.pk).owner is None
