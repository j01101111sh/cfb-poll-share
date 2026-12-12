"""Tests for the hand-made bracket pages and the pool page (#503)."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.clock import frozen_clock
from predictions.models import HumanBracket
from predictions.tests.support_brackets import LOCK_AT, NOW, BracketWorld, build_world
from predictions.tests.support_human_brackets import (
    CHALK,
    DAY,
    enter,
    play_through_quarterfinals,
)
from rankings.tests.support_results import SEASON

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

ENTER = ("predictions:bracket-enter", [SEASON, "cfp-12"])
POOL = ("predictions:bracket-pool", [SEASON, "cfp-12"])
AFTER_LOCK = LOCK_AT + DAY


def _client(user: User | None) -> Client:
    """Return a client signed in as ``user`` (anonymous when None), signed in at ``NOW``."""
    client = Client()
    if user is not None:
        with frozen_clock(NOW):
            client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _round_one_post(world: BracketWorld, **extra: str) -> dict[str, str]:
    """Return a POST body picking the better seed in all four first-round games."""
    body = {
        f"pick-{slot}": str(world.teams[seed].pk)
        for slot, seed in CHALK.items()
        if slot.startswith("r1-")
    }
    body.update({"name": "My bracket", "visibility": "instance_public"})
    body.update(extra)
    return body


@pytest.mark.parametrize(
    ("who", "status"),
    [("member", 200), ("staff", 200), ("anonymous", 302)],
)
def test_the_enter_and_pool_pages_need_a_sign_in(who: str, status: int) -> None:
    """Any signed-in member opens them; anonymous visitors are sent to sign in."""
    world = build_world()
    user = {
        "member": UserFactory.create(),
        "staff": UserFactory.create(staff=True),
        "anonymous": None,
    }[who]
    client = _client(user)
    assert world.field.pk
    with frozen_clock(NOW):
        for name, args in (ENTER, POOL):
            assert client.get(reverse(name, args=args)).status_code == status


def test_picking_round_by_round_opens_the_next_round() -> None:
    """Round one is saved, then round two's choices appear."""
    world = build_world()
    user = UserFactory.create()
    client = _client(user)
    url = reverse(*ENTER[:1], args=ENTER[1])
    with frozen_clock(NOW):
        page = client.get(url)
        assert b"pick-r1-5v12" in page.content
        assert b'name="pick-r2-1"' not in page.content
        response = client.post(url, _round_one_post(world))
        assert response.status_code == 302
        page = client.get(url)
        assert b'name="pick-r2-1"' in page.content
        assert b"4 of 11 games picked" in page.content
    entry = HumanBracket.objects.get(owner=user)
    assert entry.picks.count() == 4
    assert entry.name == "My bracket"


def test_the_enter_page_refuses_after_the_lock() -> None:
    """After the first kickoff a post saves nothing and says why."""
    world = build_world()
    user = UserFactory.create()
    client = _client(user)
    url = reverse(*ENTER[:1], args=ENTER[1])
    with frozen_clock(AFTER_LOCK):
        response = client.post(url, _round_one_post(world))
        assert response.status_code == 200
        assert b"locked" in response.content
    assert not HumanBracket.objects.exists()


def test_the_detail_page_hides_picks_from_others_until_the_lock() -> None:
    """The owner sees the picks early; another member sees them after the kickoff."""
    world = build_world()
    owner, other = UserFactory.create(), UserFactory.create()
    entry = enter(world, owner, CHALK, name="Hidden")
    url = reverse("predictions:entry", args=[entry.slug])
    with frozen_clock(NOW):
        assert b"The picked bracket" in _client(owner).get(url).content
        page = _client(other).get(url)
        assert page.status_code == 200
        assert b"Picks are hidden" in page.content
        assert b"The picked bracket" not in page.content
    with frozen_clock(AFTER_LOCK):
        assert b"The picked bracket" in _client(other).get(url).content


def test_the_detail_page_needs_a_sign_in() -> None:
    """Anonymous visitors are sent to sign in."""
    world = build_world()
    entry = enter(world, UserFactory.create(), CHALK)
    with frozen_clock(NOW):
        response = _client(None).get(reverse("predictions:entry", args=[entry.slug]))
    assert response.status_code == 302


@pytest.mark.parametrize(
    ("who", "status"),
    [("owner", 302), ("other", 403), ("staff", 403), ("anonymous", 302)],
)
def test_only_the_owner_changes_name_and_sharing(who: str, status: int) -> None:
    """The settings post works for the owner; others get 403, anonymous a redirect."""
    world = build_world()
    owner = UserFactory.create()
    entry = enter(world, owner, CHALK)
    user = {
        "owner": owner,
        "other": UserFactory.create(),
        "staff": UserFactory.create(staff=True),
        "anonymous": None,
    }[who]
    url = reverse("predictions:entry-settings", args=[entry.slug])
    with frozen_clock(NOW):
        response = _client(user).post(
            url, {"name": "Renamed", "visibility": "link_only"}
        )
    assert response.status_code == status
    entry.refresh_from_db()
    assert entry.name == ("Renamed" if who == "owner" else entry.name)


def test_a_member_cannot_edit_another_members_entry_through_the_enter_page() -> None:
    """The enter page always works on the signed-in member's own entry."""
    world = build_world()
    owner, other = UserFactory.create(), UserFactory.create()
    entry = enter(world, owner, CHALK, name="Owner's")
    with frozen_clock(NOW):
        _client(other).post(
            reverse(*ENTER[:1], args=ENTER[1]), _round_one_post(world, name="Mine")
        )
    entry.refresh_from_db()
    assert entry.name == "Owner's"
    assert entry.picks.count() == 11
    assert HumanBracket.objects.filter(owner=other).count() == 1


def test_the_pool_page_lists_shared_entries_with_paths_to_win() -> None:
    """After the quarterfinals the page names each entry's fate."""
    world = build_world()
    viewer = UserFactory.create()
    enter(world, UserFactory.create(), CHALK, name="Shared chalk")
    play_through_quarterfinals(world)
    with frozen_clock(AFTER_LOCK):
        page = _client(viewer).get(reverse(POOL[0], args=POOL[1]))
    assert page.status_code == 200
    assert b"Shared chalk" in page.content
    assert b"Paths to win" in page.content
    assert b"Clinched" in page.content


def test_the_field_and_index_pages_link_to_the_entry_pages() -> None:
    """Members can reach the pool and their own entry from the existing pages."""
    world = build_world()
    user = UserFactory.create()
    entry = enter(world, user, CHALK)
    with frozen_clock(NOW):
        field_page = _client(user).get(
            reverse("predictions:bracket-field", args=[SEASON, "cfp-12"])
        )
        index = _client(user).get(reverse("predictions:brackets"))
    assert reverse(*POOL[:1], args=POOL[1]).encode() in field_page.content
    assert (
        reverse("predictions:entry", args=[entry.slug]).encode() in field_page.content
    )
    assert reverse("predictions:entry", args=[entry.slug]).encode() in index.content
    assert world.field.pk
