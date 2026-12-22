"""Tests for the game page (#557)."""

from datetime import UTC, datetime

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from forum.tests.factories import ThreadFactory
from stats.models import SeasonType
from stats.services.game_page import GameStatus, build_game_page
from stats.services.team_profile_page import build_team_profile
from stats.tests.factories import GameFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _url(pk: int) -> str:
    """Return the page URL of game ``pk``."""
    return reverse("stats:game-page", kwargs={"pk": pk})


def test_final_game_shows_score_and_winner() -> None:
    """A completed game is Final and marks the side with more points."""
    game = GameFactory.create(home_points=31, away_points=17, completed=True)
    page = build_game_page(game.pk)
    assert page.status is GameStatus.FINAL
    assert page.home.is_winner
    assert not page.away.is_winner


def test_unplayed_game_has_no_winner() -> None:
    """A scheduled game has no scores and no winner."""
    page = build_game_page(GameFactory.create().pk)
    assert page.status is GameStatus.SCHEDULED
    assert not page.home.is_winner
    assert not page.away.is_winner


def test_cancelled_beats_other_flags() -> None:
    """Cancelled wins over completed and missing-from-feed."""
    game = GameFactory.create(cancelled=True, completed=True, missing_from_feed=True)
    assert build_game_page(game.pk).status is GameStatus.CANCELLED


def test_missing_from_feed_status() -> None:
    """An unfinished game absent from the feed says so."""
    game = GameFactory.create(missing_from_feed=True)
    assert build_game_page(game.pk).status is GameStatus.NOT_IN_FEED


def test_week_label_and_notes() -> None:
    """Postseason games skip the week number; flags become notes."""
    game = GameFactory.create(
        season_type=SeasonType.POSTSEASON, neutral_site=True, conference_game=True
    )
    page = build_game_page(game.pk)
    assert page.week_label.endswith("Postseason")
    assert page.venue_notes == ("Neutral site", "Conference game")
    assert build_game_page(GameFactory.create(week=4).pk).week_label.endswith("Week 4")


def test_tbd_kickoff_hides_time(client: Client) -> None:
    """A game with a placeholder time shows only the date."""
    game = GameFactory.create(
        start_date=datetime(2025, 9, 6, 4, 0, tzinfo=UTC), start_time_tbd=True
    )
    html = client.get(_url(game.pk)).content.decode()
    assert "time to be decided" in html
    assert "04:00" not in html


def test_kickoff_is_labelled_with_the_zone_shown(client: Client) -> None:
    """The time is converted to the site zone and says which zone it is."""
    game = GameFactory.create(
        start_date=datetime(2025, 9, 6, 23, 30, tzinfo=UTC), start_time_tbd=False
    )
    html = client.get(_url(game.pk)).content.decode()
    assert "19:30 EDT" in " ".join(html.split())


def test_unknown_game_is_404(client: Client) -> None:
    """A game id that is not stored answers 404."""
    assert client.get(_url(999_999)).status_code == 404


def test_anonymous_sees_game_but_not_threads(client: Client) -> None:
    """The game is public; thread titles are for signed-in members only."""
    game = GameFactory.create()
    ThreadFactory.create(game=game, title="Secret take")
    response = client.get(_url(game.pk))
    html = response.content.decode()
    assert response.status_code == 200
    assert game.home_team_season.team.school in html
    assert "Secret take" not in html
    assert "Sign in to read" in html


def test_member_sees_visible_threads_only(client: Client) -> None:
    """Members see the game's threads, never hidden ones or other games'."""
    game = GameFactory.create()
    ThreadFactory.create(game=game, title="Open thread")
    ThreadFactory.create(game=game, title="Hidden thread", is_hidden=True)
    ThreadFactory.create(game=GameFactory.create(), title="Other game thread")
    client.force_login(UserFactory.create())
    html = client.get(_url(game.pk)).content.decode()
    assert "Open thread" in html
    assert "Hidden thread" not in html
    assert "Other game thread" not in html
    assert f"?game={game.pk}" in html


def test_staff_sees_hidden_threads(client: Client) -> None:
    """Staff see hidden threads, as everywhere in the forum."""
    game = GameFactory.create()
    ThreadFactory.create(game=game, title="Hidden thread", is_hidden=True)
    client.force_login(UserFactory.create(staff=True))
    assert "Hidden thread" in client.get(_url(game.pk)).content.decode()


def test_member_without_threads_sees_empty_note(client: Client) -> None:
    """A member sees a note when nobody has started a thread."""
    game = GameFactory.create()
    client.force_login(UserFactory.create())
    assert (
        "No threads about this game yet." in client.get(_url(game.pk)).content.decode()
    )


def test_late_kickoff_keeps_its_local_date_on_profile_tables() -> None:
    """A night game is dated by the display zone, not by the UTC calendar."""
    game = GameFactory.create(
        start_date=datetime(2025, 9, 7, 0, 30, tzinfo=UTC),
        start_time_tbd=False,
        completed=True,
        home_points=21,
        away_points=14,
    )
    with timezone.override("America/New_York"):
        profile = build_team_profile(game.home_team_season.team.pk, {})
    assert profile.game_log is not None
    assert profile.game_log.rows[0][2].value == "Sep 6"
