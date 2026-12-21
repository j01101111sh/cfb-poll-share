"""Tests for searching and filtering the predictive leaderboard (#812)."""

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import PredictiveModel
from predictions.services.leaderboard import (
    STATUS_ACTIVE,
    STATUS_RETIRED,
    BoardFilters,
    build_leaderboard,
)
from predictions.tests.factories import (
    ModelSeasonSummaryFactory,
    PredictiveModelFactory,
)
from rankings.models import Mode, Visibility
from rankings.services.gallery_filter import RankingKind
from rankings.tests.factories import RankingConfigFactory
from stats.tests.factories import SeasonFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


@pytest.fixture(autouse=True)
def _threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the qualifying threshold at 25 games."""
    monkeypatch.setattr("predictions.services.leaderboard.min_graded", lambda: 25)


def _model(**kwargs: object) -> PredictiveModel:
    """Create a public model with a graded 2025 season."""
    model = PredictiveModelFactory.create(
        visibility=Visibility.INSTANCE_PUBLIC, **kwargs
    )
    ModelSeasonSummaryFactory.create(
        model=model, season=SeasonFactory.create(year=2025), graded=30, su_correct=20
    )
    return model


def _names(filters: BoardFilters) -> set[str]:
    """Return the names of the ranked models under ``filters``."""
    board = build_leaderboard("2025", filters=filters)
    return {r.best.model.name for r in board.ranked}


def test_search_matches_model_name_and_owner() -> None:
    """The text matches the model's name, or its owner's name."""
    _model(name="Resume model")
    _model(name="Other", owner=UserFactory.create(display_name="Priya Rao"))
    assert _names(BoardFilters(query="resume")) == {"Resume model"}
    assert _names(BoardFilters(query="priya")) == {"Other"}
    assert len(_names(BoardFilters())) == 2


def test_kind_filters_by_source_ranking() -> None:
    """A model is of the kind of ranking it was made from."""
    _model(
        name="From points", source_ranking=RankingConfigFactory.create(mode=Mode.POINTS)
    )
    _model(name="From formula", source_ranking=RankingConfigFactory.create())
    _model(name="No source", source_ranking=None)
    assert _names(BoardFilters(kind=RankingKind.POINTS)) == {"From points"}
    assert _names(BoardFilters(kind=RankingKind.FORMULA)) == {"From formula"}


def test_status_filters_active_and_retired() -> None:
    """Retired models can be shown or hidden."""
    _model(name="Live")
    _model(name="Old", retired_at=timezone.now())
    assert _names(BoardFilters(status=STATUS_ACTIVE)) == {"Live"}
    assert _names(BoardFilters(status=STATUS_RETIRED)) == {"Old"}


def test_filters_never_show_link_only_models() -> None:
    """Searching cannot surface a model that is not public."""
    hidden = PredictiveModelFactory.create(
        name="Secret resume", visibility=Visibility.LINK_ONLY
    )
    ModelSeasonSummaryFactory.create(
        model=hidden, season=SeasonFactory.create(year=2025), graded=30, su_correct=20
    )
    assert _names(BoardFilters(query="resume")) == set()


def test_page_applies_filters_and_keeps_them_in_the_form() -> None:
    """The page reads q, kind and status, and shows the filtered empty state."""
    _model(name="Resume model")
    user = UserFactory.create()
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    url = reverse("predictions:index")
    body = client.get(url, {"season": "2025", "q": "resume"}).content.decode()
    assert "Resume model" in body
    assert 'value="resume"' in body
    none = client.get(url, {"season": "2025", "q": "zzz"}).content.decode()
    assert "No ranked model matches." in none
    stale = client.get(url, {"season": "2025", "kind": "bogus"})
    assert stale.status_code == 200
