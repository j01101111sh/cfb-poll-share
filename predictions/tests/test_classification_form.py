"""Tests for the classification form, the model page, preview and fork button."""

from datetime import timedelta

import pytest
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import Pick, PredictiveModel
from predictions.services.classify import hash_snapshot, snapshot_config
from predictions.services.lineage import next_version_number, versions_of
from predictions.services.preview import preview_picks
from predictions.tests.factories import PredictiveModelFactory
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import Game
from stats.tests.factories import GameFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

WEEK_1 = {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0), "Charlie": (300.0, 2.0)}
NOW = week_start(2) - timedelta(days=1)


def _world() -> Fixture:
    """Play week 1 for three teams, ranked on game-level stats."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    add_game(fixture, 1, week_start(1), WEEK_1)
    return fixture


def _upcoming(fixture: Fixture, home: str, away: str) -> Game:
    """Schedule a week 2 game between two of the fixture's teams."""
    return GameFactory.create(
        season_id=SEASON,
        week=2,
        start_date=week_start(2),
        home_team_season=fixture.teams[home],
        away_team_season=fixture.teams[away],
    )


def _owner_client(client: Client, ranking_owner: object) -> Client:
    """Sign ``client`` in as ``ranking_owner``."""
    client.login(
        username=getattr(ranking_owner, "username"),  # noqa: B009  # owner is a User
        password=DEFAULT_PASSWORD,
    )
    return client


def _login(client: Client, **traits: bool) -> Client:
    """Sign ``client`` in as a new user with ``traits``."""
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _locked_model(**fields: object) -> PredictiveModel:
    """Create a locked model owned by a fresh user."""
    return PredictiveModelFactory.create(first_locked_at=timezone.now(), **fields)


def test_preview_scores_next_week_without_storing_anything() -> None:
    """The preview forecasts the next week's games and writes no rows."""
    fixture = _world()
    game = _upcoming(fixture, "Alpha", "Charlie")
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModel(
        hfa_points=2.5, config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    preview = preview_picks(model, now=NOW)
    [row] = [row for row in preview.rows if row.game == game]
    assert row.reason is None
    assert row.pick_home is True
    assert row.margin is not None
    assert row.margin > 2.5  # home-field plus a positive composite gap
    assert not preview.params_stored
    assert preview.week == 2
    assert not Pick.objects.exists()
    assert not PredictiveModel.objects.exists()


def test_preview_names_a_team_it_cannot_score() -> None:
    """With no earlier games a team has no score, and no guess is made."""
    fixture = _world()
    _upcoming(fixture, "Alpha", "Charlie")
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModel(hfa_points=2.5, config_snapshot=snapshot)
    # Before week 1 was played nobody has a score.
    preview = preview_picks(model, now=week_start(1) - timedelta(days=1))
    assert preview.rows
    assert all(row.reason is not None and row.margin is None for row in preview.rows)


def test_preview_is_empty_without_upcoming_games() -> None:
    """No future games gives an empty preview, not an error."""
    fixture = _world()
    model = PredictiveModel(
        hfa_points=2.5, config_snapshot=snapshot_config(fixture.config)
    )
    preview = preview_picks(model, now=week_start(5))
    assert preview.rows == ()
    assert preview.week is None


def test_preview_uses_stored_parameters() -> None:
    """A model that has stored k and sigma previews with them."""
    fixture = _world()
    _upcoming(fixture, "Alpha", "Charlie")
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot_config(fixture.config), k=4.0, sigma=9.0
    )
    preview = preview_picks(model, now=NOW)
    assert preview.params_stored
    assert (preview.params.k, preview.params.sigma) == (4.0, 9.0)


def test_form_shows_default_hfa_k_and_a_not_locked_preview(client: Client) -> None:
    """The owner's form has the default HFA, k and a preview labelled not locked."""
    fixture = _world()
    _upcoming(fixture, "Alpha", "Charlie")
    ranking = fixture.config
    _owner_client(client, ranking.owner)
    response = client.get(reverse("predictions:classify", args=[ranking.slug]))
    page = response.content.decode()
    assert response.status_code == 200
    assert 'value="2.5"' in page
    assert f'value="{ranking.title}"' in page
    assert "Not locked" in page
    assert "k (points per composite unit)" in page


def test_form_creates_model_with_chosen_name_and_hfa(client: Client) -> None:
    """Submitting makes version 1 and opens its page."""
    ranking = _world().config
    _owner_client(client, ranking.owner)
    response = client.post(
        reverse("predictions:classify", args=[ranking.slug]),
        {"name": "Sharp Model", "hfa_points": "3.5"},
    )
    [model] = PredictiveModel.objects.all()
    assert response.status_code == 302
    assert response["Location"] == reverse("predictions:model", args=[model.slug])
    assert (model.name, model.hfa_points, model.slug) == (
        "Sharp Model",
        3.5,
        "sharp-model-v1",
    )


@pytest.mark.parametrize("hfa", ["99", "-50", "abc", ""])
def test_form_rejects_bad_hfa(client: Client, hfa: str) -> None:
    """An out-of-range or missing HFA re-shows the form and creates nothing."""
    ranking = _world().config
    _owner_client(client, ranking.owner)
    response = client.post(
        reverse("predictions:classify", args=[ranking.slug]),
        {"name": "X", "hfa_points": hfa},
    )
    assert response.status_code == 200
    assert not PredictiveModel.objects.exists()


def test_form_rejects_blank_name(client: Client) -> None:
    """A model needs a name."""
    ranking = _world().config
    _owner_client(client, ranking.owner)
    response = client.post(
        reverse("predictions:classify", args=[ranking.slug]),
        {"name": "", "hfa_points": "2.5"},
    )
    assert response.status_code == 200
    assert not PredictiveModel.objects.exists()


def test_form_anonymous_is_sent_to_sign_in(client: Client) -> None:
    """Anonymous visitors cannot open the form."""
    ranking = _world().config
    response = client.get(reverse("predictions:classify", args=[ranking.slug]))
    assert response.status_code == 302
    assert "login" in response["Location"]


@pytest.mark.parametrize("traits", [{}, {"staff": True}], ids=["member", "staff"])
def test_form_get_refuses_non_owners(client: Client, traits: dict[str, bool]) -> None:
    """Another member and staff get 403 on the form, as on submitting it."""
    ranking = _world().config
    _login(client, **traits)
    assert (
        client.get(reverse("predictions:classify", args=[ranking.slug])).status_code
        == 403
    )


def test_model_page_shows_status_lineage_and_tracking(client: Client) -> None:
    """An unlocked model says so, with when tracking started and its recipe."""
    fixture = _world()
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot_config(fixture.config),
        source_ranking=fixture.config,
    )
    _login(client)
    page = client.get(reverse("predictions:model", args=[model.slug])).content.decode()
    assert "Not locked yet" in page
    assert "Tracking started" in page
    assert "Set at the first pick" in page
    assert "Versions" in page
    assert "Fork as" not in page


def test_model_page_locked_shows_lock_and_fork_for_owner(client: Client) -> None:
    """The owner of a locked model gets the next-version fork button."""
    model = _locked_model()
    assert model.owner is not None
    _owner_client(client, model.owner)
    page = client.get(reverse("predictions:model", args=[model.slug])).content.decode()
    assert "Locked since" in page
    assert "Fork as v2" in page


def test_model_page_hides_fork_from_others(client: Client) -> None:
    """Another member sees the lock status but no fork button."""
    model = _locked_model()
    _login(client)
    page = client.get(reverse("predictions:model", args=[model.slug])).content.decode()
    assert "Locked since" in page
    assert "Fork as" not in page


def test_model_page_anonymous_and_unknown(client: Client) -> None:
    """Anonymous visitors are sent to sign in, and an unknown slug is a 404."""
    model = PredictiveModelFactory.create()
    response = client.get(reverse("predictions:model", args=[model.slug]))
    assert response.status_code == 302
    _login(client)
    assert client.get(reverse("predictions:model", args=["nope-v1"])).status_code == 404


def test_model_page_lists_every_version() -> None:
    """Lineage lists all versions oldest first and counts the next number."""
    first = _locked_model(base_slug="lineage")
    second = PredictiveModelFactory.create(
        base_slug="lineage", version=2, owner=first.owner, parent=first
    )
    assert [m.version for m in versions_of(second)] == [1, 2]
    assert next_version_number(first) == 3


def test_fork_creates_next_version_for_owner(client: Client) -> None:
    """The owner forks a locked model with a new HFA and lands on version 2."""
    model = _locked_model()
    assert model.owner is not None
    _owner_client(client, model.owner)
    response = client.post(
        reverse("predictions:fork", args=[model.slug]), {"hfa_points": "1.5"}
    )
    fork = PredictiveModel.objects.get(base_slug=model.base_slug, version=2)
    assert response["Location"] == reverse("predictions:model", args=[fork.slug])
    assert fork.parent == model
    assert fork.hfa_points == 1.5
    assert not fork.is_locked
    model.refresh_from_db()
    assert model.hfa_points == 2.5  # the old version is untouched


def test_fork_of_unlocked_model_is_an_error_message(client: Client) -> None:
    """An unlocked model is edited, not forked."""
    model = PredictiveModelFactory.create()
    assert model.owner is not None
    _owner_client(client, model.owner)
    client.post(reverse("predictions:fork", args=[model.slug]), {"hfa_points": "1"})
    assert PredictiveModel.objects.count() == 1


def test_fork_rejects_bad_hfa(client: Client) -> None:
    """An out-of-range HFA forks nothing."""
    model = _locked_model()
    assert model.owner is not None
    _owner_client(client, model.owner)
    client.post(reverse("predictions:fork", args=[model.slug]), {"hfa_points": "500"})
    assert PredictiveModel.objects.count() == 1


@pytest.mark.parametrize("traits", [{}, {"staff": True}], ids=["member", "staff"])
def test_fork_refuses_non_owners(client: Client, traits: dict[str, bool]) -> None:
    """Other members and staff get 403 and nothing is forked."""
    model = _locked_model()
    _login(client, **traits)
    response = client.post(
        reverse("predictions:fork", args=[model.slug]), {"hfa_points": "1"}
    )
    assert response.status_code == 403
    assert PredictiveModel.objects.count() == 1


def test_fork_anonymous_and_get(client: Client) -> None:
    """Anonymous visitors are sent to sign in; GET is not allowed."""
    model = _locked_model()
    response = client.post(reverse("predictions:fork", args=[model.slug]))
    assert response.status_code == 302
    assert model.owner is not None
    _owner_client(client, model.owner)
    assert client.get(reverse("predictions:fork", args=[model.slug])).status_code == 405


def test_preview_links_each_game_to_its_game_page() -> None:
    """The preview partial links the matchup, also with a time to be decided."""
    fixture = _world()
    game = _upcoming(fixture, "Alpha", "Charlie")
    Game.objects.filter(pk=game.pk).update(start_time_tbd=True)
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModel(
        hfa_points=2.5, config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    html = render_to_string(
        "predictions/_preview.html", {"preview": preview_picks(model, now=NOW)}
    )
    assert f'href="{reverse("stats:game-page", args=[game.pk])}"' in html
