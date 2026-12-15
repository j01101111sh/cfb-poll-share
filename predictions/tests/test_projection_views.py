"""Permission and display tests for the projection page (#502)."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import PredictiveModel, SeasonProjection
from predictions.tests.support_locks import world
from rankings.tests.support_results import SEASON

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


@pytest.fixture(autouse=True)
def _current_season(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the fixture season the current one."""
    monkeypatch.setattr("predictions.views.projection.current_season", lambda: SEASON)


def _client(user: User | None) -> Client:
    """Return a client signed in as ``user``, or anonymous."""
    client = Client()
    if user is not None:
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _owned_model() -> tuple[PredictiveModel, User]:
    """Make a model and return it with its owner."""
    _fixture, model = world()
    owner = UserFactory.create()
    PredictiveModel.objects.filter(pk=model.pk).update(owner=owner)
    model.refresh_from_db()
    return model, owner


def test_anonymous_is_sent_to_sign_in() -> None:
    """Anonymous visitors cannot read or refresh."""
    model, _ = _owned_model()
    page = _client(None).get(reverse("predictions:projection", args=[model.slug]))
    post = _client(None).post(
        reverse("predictions:projection-refresh", args=[model.slug])
    )
    assert page.status_code == 302
    assert post.status_code == 302


@pytest.mark.parametrize("who", ["owner", "other", "staff"])
def test_any_member_can_read_and_page_shows_projection_label(who: str) -> None:
    """Members read the page, which says it is a projection and has no button."""
    model, owner = _owned_model()
    user = {
        "owner": owner,
        "other": UserFactory.create(),
        "staff": UserFactory.create(staff=True),
    }[who]
    response = _client(user).get(reverse("predictions:projection", args=[model.slug]))
    assert response.status_code == 200
    content = response.content.decode()
    assert "not a pick" in content
    assert ("Recompute projection" in content) == (who == "owner")


def test_page_shows_stored_rows_without_running_the_simulation() -> None:
    """The page reads the cache; it never computes."""
    model, owner = _owned_model()
    assert SeasonProjection.objects.count() == 0
    response = _client(owner).get(reverse("predictions:projection", args=[model.slug]))
    assert b"No projection yet" in response.content
    assert SeasonProjection.objects.count() == 0


@pytest.mark.parametrize("who", ["other", "staff"])
def test_only_the_owner_may_refresh(who: str) -> None:
    """Other members and staff get 403 and nothing is stored."""
    model, _owner = _owned_model()
    user = UserFactory.create(staff=(who == "staff"))
    response = _client(user).post(
        reverse("predictions:projection-refresh", args=[model.slug])
    )
    assert response.status_code == 403
    assert SeasonProjection.objects.count() == 0


def test_owner_refresh_queues_a_projection_and_shows_it() -> None:
    """The owner's POST runs the task and the page then lists teams."""
    model, owner = _owned_model()
    client = _client(owner)
    response = client.post(reverse("predictions:projection-refresh", args=[model.slug]))
    assert response.status_code == 302
    assert SeasonProjection.objects.filter(model=model, season_id=SEASON).exists()
    page = client.get(reverse("predictions:projection", args=[model.slug]))
    assert b"simulated seasons" in page.content


def test_unknown_model_is_404() -> None:
    """A slug that does not exist is a 404 for a signed-in member."""
    response = _client(UserFactory.create()).get(
        reverse("predictions:projection", args=["nope-v1"])
    )
    assert response.status_code == 404


def test_refresh_without_season_data_reports_it_and_queues_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression for #619: an unsynced season is reported, not queued to fail."""
    monkeypatch.setattr(
        "predictions.views.projection.current_season", lambda: SEASON + 5
    )
    model, owner = _owned_model()
    client = _client(owner)
    url = reverse("predictions:projection", args=[model.slug])
    page = client.get(url)
    assert b"nothing to project" in page.content
    assert b"Recompute projection" not in page.content
    response = client.post(
        reverse("predictions:projection-refresh", args=[model.slug]), follow=True
    )
    assert f"no {SEASON + 5} season data".encode() in response.content
    assert SeasonProjection.objects.count() == 0
