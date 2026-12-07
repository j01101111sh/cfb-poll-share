"""Tests for the predictive model, the classify service and its view."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import PredictiveModel
from predictions.services.classify import hash_snapshot, make_predictive
from predictions.services.tracking import tracks_game
from predictions.tests.factories import PredictiveModelFactory
from rankings.models import Normalization, RankingConfig
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


def _ranking(**kwargs: object) -> RankingConfig:
    """Create a ranking with one weight-2 component."""
    config = RankingConfigFactory.create(**kwargs)
    RankingComponentFactory.create(config=config, weight=Decimal(2))
    return config


def test_make_predictive_creates_version_one() -> None:
    """A new model is version 1 with slug ``<base>-v1`` and a snapshot."""
    user = UserFactory.create()
    ranking = _ranking(title="My Top Teams", owner=user)
    model = make_predictive(user, ranking, hfa_points=3.0)
    assert model.owner == user
    assert model.version == 1
    assert model.base_slug == "my-top-teams"
    assert model.slug == "my-top-teams-v1"
    assert model.source_ranking == ranking
    assert model.hfa_points == 3.0
    assert model.k is None
    assert model.sigma is None
    assert model.first_locked_at is None
    assert model.parent is None
    assert model.retired_at is None
    assert model.config_hash == hash_snapshot(model.config_snapshot)
    [component] = model.config_snapshot["components"]
    assert component["weight"] == "2"


def test_later_ranking_edits_never_change_the_model() -> None:
    """Editing, even deleting, the ranking leaves the snapshot untouched."""
    user = UserFactory.create()
    ranking = _ranking(owner=user)
    model = make_predictive(user, ranking)
    before = (dict(model.config_snapshot), model.config_hash)
    ranking.normalization = Normalization.PERCENTILE
    ranking.save()
    ranking.components.update(weight=Decimal(9))
    model.refresh_from_db()
    assert (model.config_snapshot, model.config_hash) == before
    ranking.delete()
    model.refresh_from_db()
    assert model.source_ranking is None
    assert (model.config_snapshot, model.config_hash) == before


def test_same_recipe_gives_same_hash() -> None:
    """Two models from the same recipe share a config hash."""
    user = UserFactory.create()
    ranking = _ranking(owner=user)
    first = make_predictive(user, ranking)
    second = make_predictive(user, ranking)
    assert first.config_hash == second.config_hash


def test_duplicate_names_get_distinct_slugs() -> None:
    """A name that is taken gets a random suffix, not an error."""
    one, two = UserFactory.create(), UserFactory.create()
    first = make_predictive(one, _ranking(title="Same Name", owner=one))
    second = make_predictive(two, _ranking(title="Same Name", owner=two))
    assert first.slug == "same-name-v1"
    assert second.slug != first.slug
    assert second.slug.endswith("-v1")
    assert second.slug.startswith("same-name-")


def test_empty_or_symbol_name_falls_back() -> None:
    """A title with no letters still gets a usable slug."""
    user = UserFactory.create()
    model = make_predictive(user, _ranking(title="!!!", owner=user))
    assert model.slug == "model-v1"


def test_ranking_without_stats_is_refused() -> None:
    """A recipe with no components cannot be classified."""
    user = UserFactory.create()
    ranking = RankingConfigFactory.create(owner=user)
    with pytest.raises(ValidationError):
        make_predictive(user, ranking)
    assert not PredictiveModel.objects.exists()


@pytest.mark.parametrize("hfa", [-11.0, 16.0, float("nan")])
def test_hfa_out_of_range_is_refused(hfa: float) -> None:
    """The home-field advantage must be a believable number of points."""
    user = UserFactory.create()
    with pytest.raises(ValidationError):
        make_predictive(user, _ranking(owner=user), hfa_points=hfa)


@pytest.mark.parametrize("traits", [{}, {"staff": True}], ids=["member", "staff"])
def test_only_the_owner_can_classify(traits: dict[str, bool]) -> None:
    """Other members and staff are refused; the owner is not."""
    ranking = _ranking()
    with pytest.raises(PermissionDenied):
        make_predictive(UserFactory.create(**traits), ranking)
    assert not PredictiveModel.objects.exists()


def test_database_rejects_duplicate_version_and_bad_numbers() -> None:
    """The constraints hold even if the service is bypassed."""
    model = PredictiveModelFactory.create()
    with pytest.raises(IntegrityError), transaction.atomic():
        PredictiveModelFactory.create(
            base_slug=model.base_slug, slug=f"{model.base_slug}-other"
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        PredictiveModelFactory.create(k=0.0)
    with pytest.raises(IntegrityError), transaction.atomic():
        PredictiveModelFactory.create(sigma=-1.0)


def test_deleting_owner_keeps_the_model() -> None:
    """The owner is nulled, not cascaded (ADR 0005)."""
    model = PredictiveModelFactory.create()
    assert model.owner is not None
    model.owner.delete()
    model.refresh_from_db()
    assert model.owner is None


def test_tracks_only_games_after_creation() -> None:
    """Nothing is back-filled: games before or at creation are not tracked."""
    model = PredictiveModelFactory.create()
    assert not tracks_game(model, model.created_at - timedelta(days=1))
    assert not tracks_game(model, model.created_at)
    assert tracks_game(model, model.created_at + timedelta(hours=1))


def test_retired_model_tracks_nothing() -> None:
    """A retired model makes no new picks."""
    model = PredictiveModelFactory.create(retired_at=timezone.now())
    assert not tracks_game(model, model.created_at + timedelta(days=7))


def _login(client: Client, **traits: bool) -> Client:
    """Sign ``client`` in as a new user with ``traits``."""
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_view_anonymous_is_sent_to_sign_in(client: Client) -> None:
    """Anonymous visitors are redirected and nothing is created."""
    ranking = _ranking()
    response = client.post(reverse("predictions:classify", args=[ranking.slug]))
    assert response.status_code == 302
    assert "login" in response["Location"]
    assert not PredictiveModel.objects.exists()


def test_view_put_is_not_allowed(client: Client) -> None:
    """Only GET (the form) and POST (make it) are served."""
    ranking = _ranking()
    _login(client)
    assert (
        client.put(reverse("predictions:classify", args=[ranking.slug])).status_code
        == 405
    )


@pytest.mark.parametrize("traits", [{}, {"staff": True}], ids=["member", "staff"])
def test_view_refuses_non_owners(client: Client, traits: dict[str, bool]) -> None:
    """Another member and staff both get 403 and nothing is created."""
    ranking = _ranking()
    _login(client, **traits)
    response = client.post(reverse("predictions:classify", args=[ranking.slug]))
    assert response.status_code == 403
    assert not PredictiveModel.objects.exists()


def test_view_owner_creates_model(client: Client) -> None:
    """The ranking's own owner can classify it."""
    ranking = _ranking()
    assert ranking.owner is not None
    client.login(username=ranking.owner.username, password=DEFAULT_PASSWORD)
    response = client.post(
        reverse("predictions:classify", args=[ranking.slug]),
        {"name": ranking.title, "hfa_points": "2.5"},
    )
    [model] = PredictiveModel.objects.all()
    assert response.status_code == 302
    assert response["Location"] == reverse("predictions:model", args=[model.slug])
    assert model.owner == ranking.owner
    assert model.source_ranking == ranking


def test_view_unknown_slug_is_404(client: Client) -> None:
    """An unknown ranking answers 404."""
    _login(client)
    assert (
        client.post(reverse("predictions:classify", args=["nope"])).status_code == 404
    )


def test_view_empty_ranking_shows_an_error(client: Client) -> None:
    """A ranking with no stats shows the form again with an error, creating nothing."""
    ranking = RankingConfigFactory.create()
    assert ranking.owner is not None
    client.login(username=ranking.owner.username, password=DEFAULT_PASSWORD)
    response = client.post(
        reverse("predictions:classify", args=[ranking.slug]),
        {"name": "Empty", "hfa_points": "2.5"},
    )
    assert response.status_code == 200
    assert "Add at least one stat" in response.content.decode()
    assert not PredictiveModel.objects.exists()


def test_button_is_shown_to_the_owner_only(client: Client) -> None:
    """The ranking page offers Make predictive to its owner and nobody else."""
    ranking = _ranking()
    assert ranking.owner is not None
    url = reverse("rankings:detail", args=[ranking.slug])
    _login(client)
    assert "Make predictive" not in client.get(url).content.decode()
    client.login(username=ranking.owner.username, password=DEFAULT_PASSWORD)
    page = client.get(url).content.decode()
    assert reverse("predictions:classify", args=[ranking.slug]) in page
