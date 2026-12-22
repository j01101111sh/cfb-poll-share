"""Tests for the ATS, calibration and best/worst calls on the scorecard (#490)."""

from decimal import Decimal
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import GradeResult, PredictiveModel
from predictions.services.spread_calibration import build_spread_calibration
from predictions.tests.factories import (
    GradeResultFactory,
    ModelSeasonSummaryFactory,
    PredictiveModelFactory,
)
from stats.models import Game
from stats.tests.factories import GameFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _result(
    model: PredictiveModel,
    *,
    margin: float | None,
    spread: str | None,
    actual: int,
    probability: float = 0.7,
    pick_home: bool = True,
    agreed: bool | None = True,
) -> None:
    """Grade one pick with the given lock-time numbers and final margin."""
    GradeResultFactory.create(
        pick__model=model,
        pick__game=GameFactory.create(),
        pick__margin=margin,
        pick__line_spread=None if spread is None else Decimal(spread),
        pick__home_win_probability=probability,
        pick__pick_home=pick_home,
        actual_margin=actual,
        home_points=30 if actual > 0 else 20,
        away_points=20 if actual > 0 else 30,
        su_correct=pick_home == (actual > 0),
        agreed_with_vegas=agreed,
    )


def _model() -> PredictiveModel:
    """Return a locked model."""
    return PredictiveModelFactory.create(first_locked_at=timezone.now())


def test_ats_record_with_push_and_missing_spread() -> None:
    """Pushes are counted apart and picks without a line are left out."""
    model = _model()
    _result(model, margin=10, spread="-3", actual=14)  # edge 7, covers
    _result(model, margin=10, spread="-3", actual=2)  # edge 7, misses
    _result(model, margin=10, spread="-3", actual=3)  # push
    _result(model, margin=10, spread=None, actual=14)  # no line
    overall, three, seven = build_spread_calibration(model).ats
    assert (overall.record.wins, overall.record.losses, overall.record.pushes) == (
        1,
        1,
        1,
    )
    assert overall.text == "1\u20131\u20131"
    assert three.record.n == seven.record.n == 3


def test_high_conviction_filters_narrow_the_record() -> None:
    """Edges under the threshold drop out of the filtered lines."""
    model = _model()
    _result(model, margin=10, spread="-3", actual=14)  # edge 7
    _result(model, margin=5, spread="-3", actual=9)  # edge 2
    overall, three, seven = build_spread_calibration(model).ats
    assert (overall.record.n, three.record.n, seven.record.n) == (2, 1, 1)


def test_calibration_buckets_and_chart_payload() -> None:
    """The chart carries one point per bucket, with gaps where there are no games."""
    model = _model()
    _result(model, margin=5, spread="-3", actual=7, probability=0.72)
    _result(model, margin=5, spread="-3", actual=-7, probability=0.78, pick_home=True)
    data = build_spread_calibration(model)
    assert data.has_calibration
    chart: Any = data.chart  # a JSON-shaped dict
    assert len(chart["labels"]) == 10
    assert chart["labels"][7] == "70\u201380% (2)"
    predicted, actual = chart["series"]
    assert predicted["data"][7] == 75.0
    assert actual["data"][7] == 50.0
    assert actual["data"][0] is None


def test_best_upsets_and_biggest_misses() -> None:
    """Upsets rank by underdog size; misses by how sure the model was."""
    model = _model()
    # Picked away (underdog +3.5) and won.
    _result(
        model,
        margin=-1,
        spread="-3.5",
        actual=-4,
        pick_home=False,
        probability=0.4,
        agreed=False,
    )
    # Picked away (underdog +14) and won: the better upset.
    _result(
        model,
        margin=-2,
        spread="-14",
        actual=-1,
        pick_home=False,
        probability=0.45,
        agreed=False,
    )
    # Correct pick that agreed with Vegas: not an upset.
    _result(model, margin=8, spread="-7", actual=10, agreed=True)
    # Confident miss and a milder one.
    _result(model, margin=20, spread="-10", actual=-3, probability=0.95, agreed=True)
    _result(model, margin=3, spread="-1", actual=-3, probability=0.6, agreed=True)
    data = build_spread_calibration(model)
    assert [len(data.upsets.rows), len(data.misses.rows)] == [2, 2]
    first_upset = data.upsets.rows[0]
    assert "-14" in str(first_upset[2].value)
    assert str(data.misses.rows[0][3].value) == "95.0%"


def test_empty_model_has_no_ats_or_calibration() -> None:
    """Nothing graded gives empty sections rather than errors."""
    data = build_spread_calibration(_model())
    assert not data.has_ats
    assert not data.has_calibration
    assert not data.upsets.rows


def test_season_filter_narrows_the_record() -> None:
    """A season argument counts only that season's games."""
    model = _model()
    _result(model, margin=10, spread="-3", actual=14)
    season = str(_season_of(model))
    assert build_spread_calibration(model, season).ats[0].record.n == 1
    assert build_spread_calibration(model, "1900").ats[0].record.n == 0


def _season_of(model: PredictiveModel) -> int:
    """Return the season of the model's first graded game."""
    result = GradeResult.objects.select_related("game").get(model=model)
    season: int = result.game.season_id
    return season


def _client_for(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(
        username=getattr(user, "username"),  # noqa: B009  # user is a User
        password=DEFAULT_PASSWORD,
    )
    return client


def test_page_shows_ats_calibration_and_calls() -> None:
    """The model page carries the three new sections once games are graded."""
    model = _model()
    _result(model, margin=10, spread="-3", actual=14)
    ModelSeasonSummaryFactory.create(model=model, graded=1, su_correct=1)
    page = (
        _client_for(model.owner)
        .get(reverse("predictions:model", args=[model.slug]))
        .content.decode()
    )
    assert "Against the spread" in page
    assert "Calibration chart" in page
    assert 'id="calibration-data"' in page
    assert "Best upset calls" in page
    assert "Biggest misses" in page


@pytest.mark.parametrize(
    ("who", "status"), [("owner", 200), ("other", 200), ("staff", 200), ("anon", 302)]
)
def test_page_permissions(who: str, status: int) -> None:
    """Owner, other member and staff see the sections; anonymous is redirected."""
    model = _model()
    url = reverse("predictions:model", args=[model.slug])
    clients = {
        "owner": lambda: _client_for(model.owner),
        "other": lambda: _client_for(UserFactory.create()),
        "staff": lambda: _client_for(UserFactory.create(is_staff=True)),
        "anon": Client,
    }
    assert clients[who]().get(url).status_code == status


def test_upsets_and_misses_link_each_game_to_its_game_page() -> None:
    """The game in a call row links to its page, also with no kickoff time."""
    model = _model()
    _result(model, margin=20, spread="-10", actual=-3, probability=0.95)
    game = Game.objects.get()
    Game.objects.filter(pk=game.pk).update(start_date=None, start_time_tbd=True)
    [row] = build_spread_calibration(model).misses.rows
    assert f'href="{reverse("stats:game-page", args=[game.pk])}"' in str(row[0].value)
