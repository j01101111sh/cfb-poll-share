"""Tests for making, changing and protecting a hand-made bracket (#503)."""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied

from accounts.tests.factories import UserFactory
from predictions.exceptions import BracketError
from predictions.models import HumanBracket, PredictiveModel
from predictions.services.bracket_formats import get_format
from predictions.services.bracket_real import field_seeds
from predictions.services.human_bracket import (
    can_edit_entry,
    listed_entries,
    picks_visible,
    save_entry,
    update_entry,
)
from predictions.services.human_bracket_view import entry_layout
from predictions.tests.support_brackets import (
    LOCK_AT,
    NOW,
    build_world,
    playoff_game,
)
from predictions.tests.support_human_brackets import CHALK, enter, seed_picks
from rankings.models import Visibility

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

FMT = get_format("cfp-12")


def test_a_full_bracket_is_saved_with_every_pick() -> None:
    """Saving 11 picks stores 11 rows for the owner, not locked to a model."""
    world = build_world()
    user = UserFactory.create()
    entry = enter(world, user, CHALK)
    assert entry.owner == user
    assert entry.picks.count() == 11
    assert entry.slug == f"entry-{user.pk}-{world.field.season_id}-cfp-12"
    assert not hasattr(entry, "model")


def test_saving_again_replaces_the_picks_and_keeps_one_entry() -> None:
    """A member has one entry per field; a later save changes it in place."""
    world = build_world()
    user = UserFactory.create()
    enter(world, user, CHALK, name="First")
    again = enter(world, user, {"r1-5v12": 12}, name="Second")
    assert HumanBracket.objects.filter(owner=user).count() == 1
    assert again.name == "Second"
    assert list(again.picks.values_list("slot", flat=True)) == ["r1-5v12"]


def test_changing_an_early_pick_clears_the_picks_that_depended_on_it() -> None:
    """Pick 5 twice, then change the first game to 12: the later pick of 5 goes."""
    world = build_world()
    user = UserFactory.create()
    five = world.teams[5].pk
    saved = save_entry(user, world.field, {"r1-5v12": five, "r2-4": five}, now=NOW)
    assert saved.made == 2
    assert saved.layout.dropped == ()
    saved = save_entry(
        user,
        world.field,
        {"r1-5v12": world.teams[12].pk, "r2-4": five},
        now=NOW,
    )
    assert saved.layout.dropped == ("r2-4",)
    assert list(saved.bracket.picks.values_list("slot", flat=True)) == ["r1-5v12"]


def test_a_pick_that_is_not_in_the_game_is_dropped() -> None:
    """Seed 3 cannot win the game between seeds 5 and 12."""
    world = build_world()
    layout = entry_layout(
        FMT,
        field_seeds(world.field),
        {"r1-5v12": world.teams[3].pk, "r1-6v11": world.teams[6].pk},
    )
    assert layout.dropped == ("r1-5v12",)
    assert layout.picks == {"r1-6v11": world.teams[6].pk}


def test_a_later_game_opens_only_when_its_feeders_are_picked() -> None:
    """The 1 seed's game has no opponent until the 8 v 9 pick is made."""
    world = build_world()
    layout = entry_layout(FMT, field_seeds(world.field), {})
    quarter = next(item for item in layout.slots if item.slot == "r2-1")
    assert quarter.home == world.teams[1].pk
    assert quarter.away is None
    layout = entry_layout(FMT, field_seeds(world.field), {"r1-8v9": world.teams[9].pk})
    quarter = next(item for item in layout.slots if item.slot == "r2-1")
    assert (quarter.home, quarter.away) == (world.teams[1].pk, world.teams[9].pk)


def test_saving_is_refused_at_and_after_the_first_kickoff() -> None:
    """Entries lock at the same moment as model brackets."""
    world = build_world()
    user = UserFactory.create()
    with pytest.raises(BracketError, match="locked"):
        save_entry(user, world.field, seed_picks(world, CHALK), now=LOCK_AT)
    assert not HumanBracket.objects.exists()


def test_saving_is_refused_once_a_playoff_game_has_kicked_off() -> None:
    """A game that kicked off closes entries even if the lock time was entered late."""
    world = build_world()
    playoff_game(
        world.teams[5],
        world.teams[12],
        start=NOW - timedelta(hours=1),
        home_points=1,
        away_points=0,
    )
    with pytest.raises(BracketError, match="kicked off"):
        save_entry(UserFactory.create(), world.field, {}, now=NOW)


def test_an_incomplete_field_cannot_be_entered() -> None:
    """With a seed missing there is no bracket to fill in."""
    world = build_world(complete=False)
    with pytest.raises(BracketError, match="seeds"):
        save_entry(UserFactory.create(), world.field, {}, now=NOW)


def test_a_bad_visibility_is_refused() -> None:
    """Only the known visibility choices are accepted."""
    world = build_world()
    with pytest.raises(BracketError, match="who can see"):
        save_entry(UserFactory.create(), world.field, {}, visibility="nope", now=NOW)


def test_only_the_owner_edits_an_entry() -> None:
    """The owner may; another member, staff and anonymous visitors may not."""
    world = build_world()
    owner = UserFactory.create()
    entry = enter(world, owner, CHALK)
    assert can_edit_entry(owner, entry)
    assert not can_edit_entry(UserFactory.create(), entry)
    assert not can_edit_entry(UserFactory.create(staff=True), entry)
    assert not can_edit_entry(None, entry)
    with pytest.raises(PermissionDenied):
        update_entry(
            UserFactory.create(staff=True), entry, name="x", visibility="link_only"
        )
    update_entry(owner, entry, name="Renamed", visibility=Visibility.LINK_ONLY)
    entry.refresh_from_db()
    assert (entry.name, entry.visibility) == ("Renamed", Visibility.LINK_ONLY)
    assert entry.picks.count() == 11  # settings never touch the picks


def test_settings_can_change_after_the_lock_but_not_the_picks() -> None:
    """Rename and sharing stay open; saving picks does not."""
    world = build_world()
    owner = UserFactory.create()
    entry = enter(world, owner, CHALK)
    update_entry(owner, entry, name="After", visibility=Visibility.INSTANCE_PUBLIC)
    with pytest.raises(BracketError):
        save_entry(owner, world.field, {}, now=LOCK_AT + timedelta(days=1))
    assert entry.picks.count() == 11


def test_other_members_picks_stay_hidden_until_the_lock() -> None:
    """Before the first kickoff only the owner may see the picks."""
    world = build_world()
    owner = UserFactory.create()
    other = UserFactory.create()
    entry = enter(world, owner, CHALK)
    assert picks_visible(owner, entry, NOW)
    assert not picks_visible(other, entry, NOW)
    assert picks_visible(other, entry, LOCK_AT)


def test_lists_show_public_entries_and_the_viewers_own() -> None:
    """A link-only entry is listed for its owner only; anonymous sees nothing."""
    world = build_world()
    owner, other = UserFactory.create(), UserFactory.create()
    private = enter(world, owner, CHALK, visibility=Visibility.LINK_ONLY)
    public = enter(world, other, CHALK)
    assert set(listed_entries(owner, world.field)) == {private, public}
    assert set(listed_entries(other, world.field)) == {public}
    assert not listed_entries(None, world.field).exists()


def test_a_hand_made_bracket_never_creates_or_joins_a_model() -> None:
    """It is a separate type: no predictive model is made, so no leaderboard row."""
    world = build_world()
    before = PredictiveModel.objects.count()
    enter(world, UserFactory.create(), CHALK)
    assert PredictiveModel.objects.count() == before
    assert "model" not in {f.name for f in HumanBracket._meta.get_fields()}
