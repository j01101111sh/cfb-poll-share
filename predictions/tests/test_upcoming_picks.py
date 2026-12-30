"""Tests for the upcoming picks service, partial and page (E8-08)."""

from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.clock import frozen_clock
from predictions.models import Pick, PredictiveModel
from predictions.services.picks import generate_picks
from predictions.services.upcoming_picks import upcoming_picks
from predictions.tests.factories import MissedLockFactory
from predictions.tests.support_locks import KICKOFF, LEAD, upcoming, world

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

# Inside the lock window, and well before it opens.
IN_WINDOW = KICKOFF - LEAD / 2
EARLY = KICKOFF - timedelta(days=1)


def _login(client: Client, user: object) -> None:
    """Sign ``client`` in as ``user``."""
    client.login(
        username=getattr(user, "username"),  # noqa: B009  # user is a User
        password=DEFAULT_PASSWORD,
    )


def test_unlocked_game_is_provisional_with_lock_times() -> None:
    """Before the window opens a game shows a forecast and when it locks."""
    fixture, model = world()
    upcoming(fixture)
    [row] = upcoming_picks(model, now=EARLY).rows
    assert not row.locked
    assert row.locked_at is None
    assert row.deadline == KICKOFF
    assert row.opens_at == KICKOFF - LEAD
    assert row.margin is not None
    assert not Pick.objects.exists()  # provisional rows store nothing


def test_locked_pick_shows_lock_time_and_is_read_from_the_pick() -> None:
    """A locked game reads the stored pick, not a fresh forecast."""
    fixture, model = world()
    game = upcoming(fixture)
    generate_picks(model, now=IN_WINDOW)
    pick = Pick.objects.get(model=model, game=game)
    # A stored margin the live scores would never produce proves it is not recomputed.
    Pick.objects.filter(pk=pick.pk).update(margin=99.0)
    [row] = upcoming_picks(model, now=IN_WINDOW).rows
    assert row.locked
    assert row.locked_at == pick.created_at
    assert row.margin == 99.0


def test_other_models_picks_and_voided_picks_are_not_shown() -> None:
    """Only this model's live picks appear as locked."""
    fixture, model = world()
    game = upcoming(fixture)
    generate_picks(model, now=IN_WINDOW)
    Pick.objects.filter(game=game).update(voided_at=IN_WINDOW, void_reason="postponed")
    [row] = upcoming_picks(model, now=IN_WINDOW).rows
    assert not row.locked


def test_game_with_missed_lock_is_marked() -> None:
    """A game whose lock was missed is not offered as a provisional pick."""
    fixture, model = world()
    game = upcoming(fixture)
    MissedLockFactory.create(model=model, game=game, deadline=KICKOFF)
    [row] = upcoming_picks(model, now=EARLY).rows
    assert row.missed
    assert not row.locked


def test_untracked_game_is_left_out() -> None:
    """A game that kicks off before the model was made is not tracked."""
    fixture, model = world()
    upcoming(fixture)
    PredictiveModel.objects.filter(pk=model.pk).update(
        created_at=KICKOFF + timedelta(hours=1)
    )
    model.refresh_from_db()
    assert upcoming_picks(model, now=EARLY).rows == ()


def test_retired_model_has_no_provisional_rows() -> None:
    """A retired model makes no new picks, so nothing is provisional."""
    fixture, model = world()
    upcoming(fixture)
    PredictiveModel.objects.filter(pk=model.pk).update(retired_at=EARLY)
    model.refresh_from_db()
    assert upcoming_picks(model, now=EARLY).rows == ()


def test_page_labels_provisional_and_locked_rows(client: Client) -> None:
    """The page labels each row and shows a countdown for provisional ones."""
    fixture, model = world()
    first = upcoming(fixture)
    upcoming(fixture, "Charlie", "Bravo", start_date=KICKOFF + timedelta(days=2))
    # ``before`` keeps the pick run to the first game's window, as the sweep does.
    generate_picks(model, now=IN_WINDOW, before=KICKOFF)
    assert Pick.objects.filter(game=first).exists()
    with frozen_clock(IN_WINDOW):
        _login(client, UserFactory.create())
        response = client.get(reverse("predictions:upcoming", args=[model.slug]))
    page = response.content.decode()
    assert response.status_code == 200
    assert "Locked" in page
    assert "Provisional" in page
    assert "left" in page or "window opens in" in page


def test_page_shows_times_in_the_viewers_time_zone(client: Client) -> None:
    """Lock and kickoff times follow the member's time zone setting."""
    fixture, model = world()
    upcoming(fixture)
    user = UserFactory.create(time_zone="Pacific/Honolulu")
    with frozen_clock(EARLY):
        _login(client, user)
        page = client.get(reverse("predictions:upcoming", args=[model.slug])).content
    assert b"HST" in page


def test_page_permissions(client: Client) -> None:
    """Anonymous visitors sign in; signed-in members, owner and staff may read."""
    _, model = world()
    url = reverse("predictions:upcoming", args=[model.slug])
    anonymous = client.get(url)
    assert anonymous.status_code == 302
    assert "login" in anonymous["Location"]
    for user in (model.owner, UserFactory.create(), UserFactory.create(is_staff=True)):
        _login(client, user)
        assert client.get(url).status_code == 200


def test_unknown_model_is_404(client: Client) -> None:
    """A slug that matches no model is a 404."""
    _login(client, UserFactory.create())
    assert (
        client.get(reverse("predictions:upcoming", args=["nope-v1"])).status_code == 404
    )


def test_page_links_each_game_to_its_game_page(client: Client) -> None:
    """A game with a time still to be decided links to its page like any other."""
    fixture, model = world()
    game = upcoming(fixture, start_time_tbd=True)
    with frozen_clock(EARLY):
        _login(client, model.owner)
        page = client.get(reverse("predictions:upcoming", args=[model.slug]))
    assert f'href="{reverse("stats:game-page", args=[game.pk])}"' in (
        page.content.decode()
    )
