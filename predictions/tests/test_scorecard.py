"""Tests for the model scorecard service and page (E10-01)."""

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import ExclusionReason
from predictions.services.scorecard import build_scorecard
from predictions.tests.factories import (
    GradeResultFactory,
    ModelSeasonSummaryFactory,
    PredictiveModelFactory,
)
from rankings.models import Visibility
from stats.tests.factories import GameFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _summary(model: object, **counts: int) -> None:
    """Create a season summary for ``model`` with the given counts."""
    ModelSeasonSummaryFactory.create(model=model, **counts)


def test_tiles_pair_each_rate_with_its_matched_baseline() -> None:
    """Baselines are scored on the games they called, with the difference."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    _summary(
        model,
        graded=10,
        su_correct=7,
        vegas_games=8,
        vegas_model_correct=5,
        vegas_baseline_correct=6,
        vegas_disagree_games=4,
        vegas_disagree_model_won=3,
    )
    card = build_scorecard(model)
    assert card.su_rate == 0.7
    vegas, ap, _cfp = card.su_baselines
    assert (vegas.n, vegas.model_rate, vegas.baseline_rate) == (8, 0.625, 0.75)
    assert vegas.difference == pytest.approx(-0.125)
    assert ap.n == 0
    assert ap.difference is None  # no calls, no comparison
    assert (card.disagreement.model_correct, card.disagreement.baseline_correct) == (
        3,
        1,
    )


def test_calibration_averages_graded_rows_only() -> None:
    """Brier, log loss and MAE average graded rows and skip excluded ones."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    for brier in (0.1, 0.3):
        GradeResultFactory.create(
            pick__model=model,
            pick__game=GameFactory.create(),
            brier=brier,
            log_loss=0.5,
            abs_margin_error=6.0,
        )
    GradeResultFactory.create(
        model=model,
        game=GameFactory.create(),
        pick=None,
        exclusion_reason=ExclusionReason.NO_PICK,
        su_correct=None,
        brier=None,
        log_loss=None,
        abs_margin_error=None,
    )
    brier, log_loss, mae = build_scorecard(model).metrics
    assert brier.value == pytest.approx(0.2)
    assert brier.n == 2
    assert (log_loss.value, mae.value) == (0.5, 6.0)


def test_calibration_is_empty_without_results() -> None:
    """With nothing graded the metrics are None and say so."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    card = build_scorecard(model)
    assert card.graded == 0
    assert all(m.value is None and m.n == 0 for m in card.metrics)


def test_unknown_season_falls_back_to_all() -> None:
    """A season the model has no results for, or garbage, means all seasons."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    _summary(model, graded=2, su_correct=1)
    assert build_scorecard(model, "1900").season == ""
    assert build_scorecard(model, "abc").season == ""


def _client_for(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(
        username=getattr(user, "username"),  # noqa: B009  # user is a User
        password=DEFAULT_PASSWORD,
    )
    return client


def test_page_shows_header_tiles_and_upcoming_for_a_locked_model() -> None:
    """A locked model's page carries the tiles and the upcoming picks partial."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    _summary(model, graded=10, su_correct=7)
    response = _client_for(model.owner).get(
        reverse("predictions:model", args=[model.slug])
    )
    page = response.content.decode()
    assert response.status_code == 200
    assert "Scorecard" in page
    assert "70.0%" in page
    assert "Brier score" in page
    picks = _client_for(model.owner).get(
        reverse("predictions:model", args=[model.slug]) + "?tab=picks"
    )
    assert "Upcoming picks" in picks.content.decode()


def test_page_says_so_when_nothing_is_graded() -> None:
    """With no graded games the page explains instead of showing zero tiles."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    page = (
        _client_for(model.owner)
        .get(reverse("predictions:model", args=[model.slug]))
        .content.decode()
    )
    assert "No games have been graded yet" in page


def test_unlocked_model_has_no_scorecard() -> None:
    """An unlocked model has nothing to score, so only its preview shows."""
    model = PredictiveModelFactory.create()
    page = (
        _client_for(model.owner)
        .get(reverse("predictions:model", args=[model.slug]))
        .content.decode()
    )
    assert "Scorecard" not in page


@pytest.mark.parametrize(
    ("visibility", "who", "status"),
    [
        (Visibility.LINK_ONLY, "other", 200),
        (Visibility.INSTANCE_PUBLIC, "other", 200),
        (Visibility.LINK_ONLY, "anonymous", 302),
        (Visibility.INSTANCE_PUBLIC, "anonymous", 302),
    ],
)
def test_page_access_by_viewer(visibility: Visibility, who: str, status: int) -> None:
    """Members open a model by link; anonymous visitors are sent to sign in."""
    model = PredictiveModelFactory.create(
        first_locked_at=timezone.now(), visibility=visibility
    )
    client = Client() if who == "anonymous" else _client_for(UserFactory.create())
    url = reverse("predictions:model", args=[model.slug])
    assert client.get(url).status_code == status


def test_staff_and_owner_open_the_page() -> None:
    """Staff and the owner both get the scorecard."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    url = reverse("predictions:model", args=[model.slug])
    staff = UserFactory.create(is_staff=True)
    assert _client_for(staff).get(url).status_code == 200
    assert _client_for(model.owner).get(url).status_code == 200
