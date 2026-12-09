"""Tests for the bracket pages: permissions, preview, lock-in and display (E14-20)."""

from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.clock import frozen_clock
from predictions.models import Bracket, PlayoffField, PlayoffSeed
from predictions.services.bracket_build import create_bracket
from predictions.tests.support_brackets import (
    LOCK_AT,
    NOW,
    BracketWorld,
    build_world,
    playoff_game,
)
from rankings.models import Visibility
from rankings.tests.support_results import SEASON

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


def _client(user: User | None) -> Client:
    """Return a client signed in as ``user`` (anonymous when None).

    The sign-in happens at ``NOW`` so the session is still valid when a test
    freezes the clock at a playoff date.
    """
    client = Client()
    if user is not None:
        with frozen_clock(NOW):
            client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _world_with_bracket() -> tuple[BracketWorld, Bracket]:
    """Make the world and lock one bracket, made at ``NOW``."""
    world = build_world()
    return world, create_bracket(world.owner, world.model, world.field, now=NOW)


def _who(world: BracketWorld, who: str) -> User | None:
    """Return the user for a role name."""
    return {
        "owner": world.owner,
        "other": UserFactory.create(),
        "staff": UserFactory.create(staff=True),
        "anonymous": None,
    }[who]


FIELD_URL = ("predictions:bracket-field", [SEASON, "cfp-12"])


@pytest.mark.parametrize(
    ("who", "status"),
    [("owner", 200), ("other", 200), ("staff", 200), ("anonymous", 302)],
)
def test_index_and_field_and_detail_need_a_sign_in(who: str, status: int) -> None:
    """Any signed-in member sees the pages; anonymous visitors go to sign in."""
    world, bracket = _world_with_bracket()
    client = _client(_who(world, who))
    with frozen_clock(NOW):
        for name, args in (
            ("predictions:brackets", []),
            FIELD_URL,
            ("predictions:bracket", [bracket.slug]),
        ):
            assert client.get(reverse(name, args=args)).status_code == status


def test_the_field_page_shows_seeds_baselines_and_public_brackets_only() -> None:
    """A link-only bracket is listed for its owner but not for others."""
    world, bracket = _world_with_bracket()
    with frozen_clock(NOW):
        mine = _client(world.owner).get(reverse(FIELD_URL[0], args=FIELD_URL[1]))
        theirs = _client(UserFactory.create()).get(
            reverse(FIELD_URL[0], args=FIELD_URL[1])
        )
    assert bracket.name in mine.content.decode()
    body = theirs.content.decode()
    assert bracket.name not in body
    assert "Committee seeds (baseline)" in body
    assert "Vegas favorites (baseline)" in body
    assert "Seed1" in body
    Bracket.objects.filter(pk=bracket.pk).update(visibility=Visibility.INSTANCE_PUBLIC)
    with frozen_clock(NOW):
        public = _client(UserFactory.create()).get(
            reverse(FIELD_URL[0], args=FIELD_URL[1])
        )
    assert bracket.name in public.content.decode()


def test_the_field_page_offers_a_bracket_only_before_the_kickoff() -> None:
    """The make-a-bracket form is there while open and gone after the kickoff."""
    world, _ = _world_with_bracket()
    client = _client(world.owner)
    url = reverse(FIELD_URL[0], args=FIELD_URL[1])
    with frozen_clock(NOW):
        assert "Preview bracket" in client.get(url).content.decode()
    with frozen_clock(LOCK_AT + timedelta(hours=1)):
        body = client.get(url).content.decode()
    assert "Preview bracket" not in body
    assert "brackets are locked" in body


def test_the_detail_page_marks_picks_against_real_results() -> None:
    """After a game the pick shows as correct or wrong in words, with both trees."""
    world, bracket = _world_with_bracket()
    playoff_game(
        world.teams[8],
        world.teams[9],
        start=LOCK_AT + timedelta(days=1),
        home_points=30,
        away_points=3,
    )
    playoff_game(
        world.teams[5],
        world.teams[12],
        start=LOCK_AT + timedelta(days=1),
        home_points=3,
        away_points=30,
    )
    with frozen_clock(LOCK_AT + timedelta(days=3)):
        body = (
            _client(world.owner)
            .get(reverse("predictions:bracket", args=[bracket.slug]))
            .content.decode()
        )
    assert "Correct +10" in body
    assert "Wrong" in body
    assert "The picked bracket" in body
    assert "What really happened" in body
    assert "Round-by-round list" in body
    assert 'role="region"' in body
    assert "style=" not in body


def test_only_the_owner_sees_the_settings_form() -> None:
    """The name and sharing form is the owner's alone."""
    world, bracket = _world_with_bracket()
    url = reverse("predictions:bracket", args=[bracket.slug])
    with frozen_clock(NOW):
        owner = _client(world.owner).get(url).content.decode()
        other = _client(UserFactory.create()).get(url).content.decode()
    assert "Name and sharing" in owner
    assert "Name and sharing" not in other


@pytest.mark.parametrize(
    ("who", "status"),
    [("owner", 302), ("other", 403), ("staff", 403), ("anonymous", 302)],
)
def test_only_the_owner_can_change_settings(who: str, status: int) -> None:
    """Rename and visibility are the owner's; staff are refused too."""
    world, bracket = _world_with_bracket()
    client = _client(_who(world, who))
    response = client.post(
        reverse("predictions:bracket-settings", args=[bracket.slug]),
        {"name": "Renamed", "visibility": Visibility.INSTANCE_PUBLIC},
    )
    assert response.status_code == status
    bracket.refresh_from_db()
    assert (bracket.name == "Renamed") is (who == "owner")


def test_settings_reject_a_blank_name_and_keep_the_bracket() -> None:
    """A bad form changes nothing."""
    world, bracket = _world_with_bracket()
    before = bracket.name
    response = _client(world.owner).post(
        reverse("predictions:bracket-settings", args=[bracket.slug]),
        {"name": "", "visibility": Visibility.INSTANCE_PUBLIC},
    )
    assert response.status_code == 302
    bracket.refresh_from_db()
    assert bracket.name == before


def test_an_unknown_bracket_or_field_is_a_404() -> None:
    """Missing slugs and fields answer 404."""
    world = build_world()
    client = _client(world.owner)
    assert client.get(reverse("predictions:bracket", args=["nope"])).status_code == 404
    assert (
        client.get(
            reverse("predictions:bracket-field", args=[1999, "cfp-12"])
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    ("who", "status"),
    [("owner", 200), ("other", 403), ("staff", 403), ("anonymous", 302)],
)
def test_only_the_models_owner_can_preview(who: str, status: int) -> None:
    """The preview is the model owner's alone."""
    world = build_world()
    client = _client(_who(world, who))
    url = reverse("predictions:bracket-new", args=[SEASON, "cfp-12"])
    with frozen_clock(NOW):
        response = client.get(url, {"model": world.model.slug})
    assert response.status_code == status
    assert not Bracket.objects.exists()
    if status == 200:
        body = response.content.decode()
        assert "This is a preview" in body
        assert "Lock this bracket" in body
        assert not world.model.__class__.objects.get(pk=world.model.pk).is_locked


def test_preview_needs_a_model_and_shows_why_it_cannot_run() -> None:
    """No model is a 404; a closed field shows the reason and no lock button."""
    world = build_world()
    client = _client(world.owner)
    url = reverse("predictions:bracket-new", args=[SEASON, "cfp-12"])
    assert client.get(url).status_code == 404
    with frozen_clock(LOCK_AT + timedelta(hours=1)):
        body = client.get(url, {"model": world.model.slug}).content.decode()
    assert "brackets are locked" in body
    assert "Lock this bracket" not in body


@pytest.mark.parametrize(
    ("who", "status"),
    [("owner", 302), ("other", 403), ("staff", 403), ("anonymous", 302)],
)
def test_only_the_models_owner_can_lock_a_bracket(who: str, status: int) -> None:
    """POST locks for the owner; others are refused and nothing is stored."""
    world = build_world()
    client = _client(_who(world, who))
    url = reverse("predictions:bracket-new", args=[SEASON, "cfp-12"])
    with frozen_clock(NOW):
        response = client.post(
            url,
            {
                "model": world.model.slug,
                "name": "Mine",
                "visibility": Visibility.LINK_ONLY,
            },
        )
    assert response.status_code == status
    assert Bracket.objects.count() == (1 if who == "owner" else 0)
    if who == "owner":
        bracket = Bracket.objects.get()
        assert response["Location"] == reverse(
            "predictions:bracket", args=[bracket.slug]
        )
        assert bracket.name == "Mine"


def test_locking_after_the_kickoff_shows_the_error_and_stores_nothing() -> None:
    """The POST is refused once the playoff has started."""
    world = build_world()
    url = reverse("predictions:bracket-new", args=[SEASON, "cfp-12"])
    with frozen_clock(LOCK_AT + timedelta(minutes=1)):
        response = _client(world.owner).post(
            url,
            {
                "model": world.model.slug,
                "name": "Late",
                "visibility": Visibility.LINK_ONLY,
            },
        )
    assert response.status_code == 200
    assert "brackets are locked" in response.content.decode()
    assert not Bracket.objects.exists()


@pytest.mark.parametrize(
    ("who", "status"),
    [("staff", 200), ("owner", 403), ("other", 403), ("anonymous", 302)],
)
def test_only_staff_can_open_the_field_editor(who: str, status: int) -> None:
    """The editor is staff only."""
    world = build_world()
    client = _client(_who(world, who))
    response = client.get(
        reverse("predictions:bracket-field-edit"),
        {"season": SEASON, "format": "cfp-12"},
    )
    assert response.status_code == status


def test_the_field_editor_needs_a_known_season_and_format() -> None:
    """A missing or unknown target is a 404."""
    staff = UserFactory.create(staff=True)
    client = _client(staff)
    url = reverse("predictions:bracket-field-edit")
    assert client.get(url).status_code == 404
    assert client.get(url, {"season": SEASON, "format": "nope"}).status_code == 404
    assert client.get(url, {"season": "abc", "format": "cfp-12"}).status_code == 404


def test_staff_enter_a_field_through_the_form() -> None:
    """The form shows a select per seed, saves the field and opens its page."""
    world = build_world()
    PlayoffField.objects.all().delete()
    staff = UserFactory.create(staff=True)
    client = _client(staff)
    url = reverse("predictions:bracket-field-edit") + f"?season={SEASON}&format=cfp-12"
    with frozen_clock(NOW):
        page = client.get(url).content.decode()
        assert 'name="seed_12"' in page
        assert "first-round bye" in page
        data = {f"seed_{seed}": str(team.pk) for seed, team in world.teams.items()}
        data["lock_at"] = "2031-12-20T17:00"
        response = client.post(url, data)
    assert response.status_code == 302
    field = PlayoffField.objects.get()
    assert field.lock_at == LOCK_AT
    assert PlayoffSeed.objects.filter(field=field).count() == 12
    assert response["Location"] == reverse(FIELD_URL[0], args=FIELD_URL[1])


def test_the_field_form_shows_errors_and_keeps_existing_values() -> None:
    """A duplicate team is refused on the page; editing starts from the stored seeds."""
    world = build_world()
    staff = UserFactory.create(staff=True)
    client = _client(staff)
    url = reverse("predictions:bracket-field-edit") + f"?season={SEASON}&format=cfp-12"
    with frozen_clock(NOW):
        page = client.get(url).content.decode()
        assert f'value="{world.teams[1].pk}" selected' in page
        data = {f"seed_{seed}": str(team.pk) for seed, team in world.teams.items()}
        data["seed_12"] = data["seed_11"]
        data["lock_at"] = "2031-12-20T17:00"
        response = client.post(url, data)
    assert response.status_code == 200
    assert "only hold one seed" in response.content.decode()


def test_the_index_lists_fields_and_my_brackets_and_the_staff_form() -> None:
    """The index shows fields, the owner's brackets and, to staff, the setup form."""
    world, bracket = _world_with_bracket()
    with frozen_clock(NOW):
        owner = (
            _client(world.owner).get(reverse("predictions:brackets")).content.decode()
        )
        staff = (
            _client(UserFactory.create(staff=True))
            .get(reverse("predictions:brackets"))
            .content.decode()
        )
    assert "2031 · 12-team playoff" in owner
    assert bracket.name in owner
    assert "Enter or edit a field" not in owner
    assert "Enter or edit a field" in staff
    assert bracket.name not in staff


def test_the_whatif_form_runs_on_the_field_page() -> None:
    """Choosing a ranking shows it beside the field."""
    world, _ = _world_with_bracket()
    world.fixture.config.owner = world.owner
    world.fixture.config.save()
    with frozen_clock(NOW):
        response = _client(world.owner).get(
            reverse(FIELD_URL[0], args=FIELD_URL[1]),
            {"ranking": world.fixture.config.slug},
        )
    body = response.content.decode()
    assert "Your ranking" in body
    assert "Real field" in body
