"""Tests for the model game log export (E11-05)."""

import csv
import io
import json
from decimal import Decimal

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.exports import read_stream
from predictions.models import ExclusionReason, GradeResult, PredictiveModel
from predictions.services.game_log import week_value
from predictions.tests.factories import (
    GradeResultFactory,
    PickFactory,
    PredictiveModelFactory,
)
from stats.tests.factories import GameFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _url(model: PredictiveModel) -> str:
    """Return the export URL of ``model``."""
    return reverse("predictions:game-log-export", args=[model.slug])


def _client(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=getattr(user, "username"), password=DEFAULT_PASSWORD)  # noqa: B009  # a User
    return client


def _graded(
    model: PredictiveModel, *, week: int = 1, correct: bool = True, close: bool = False
) -> GradeResult:
    """Create a graded result for ``model`` in ``week``."""
    game = GameFactory.create(week=week, completed=True, home_points=30, away_points=20)
    pick = PickFactory.create(
        model=model, game=game, line_spread=Decimal("-7.0"), line_favorite="home"
    )
    return GradeResultFactory.create(
        pick=pick, su_correct=correct, close_game=close, agreed_with_vegas=True
    )


def _excluded(model: PredictiveModel, *, week: int = 1) -> GradeResult:
    """Create a result that was not graded because the game was postponed."""
    game = GameFactory.create(week=week, completed=False)
    return GradeResult.objects.create(
        model=model,
        game=game,
        pick=None,
        exclusion_reason=ExclusionReason.MISSED_LOCK,
        score_hash="0" * 64,
    )


def test_anonymous_is_sent_to_sign_in() -> None:
    """Exports need an account."""
    model = PredictiveModelFactory.create()
    assert Client().get(_url(model)).status_code == 302


@pytest.mark.parametrize("who", ["owner", "other", "staff"])
def test_any_member_who_may_open_the_model_may_export(who: str) -> None:
    """The owner, another member and staff all get the file."""
    model = PredictiveModelFactory.create()
    _graded(model)
    user = (
        model.owner if who == "owner" else UserFactory.create(is_staff=who == "staff")
    )
    response = _client(user).get(_url(model))
    assert response.status_code == 200
    assert f"model-{model.slug}-game-log" in response["Content-Disposition"]


def test_unknown_model_is_404() -> None:
    """A model that does not exist answers 404."""
    response = _client(UserFactory.create()).get(
        reverse("predictions:game-log-export", args=["nope-v1"])
    )
    assert response.status_code == 404


def test_rows_have_pick_line_result_and_status() -> None:
    """A graded row carries the lock-time line and outcome; an excluded one its reason."""
    model = PredictiveModelFactory.create()
    graded = _graded(model)
    _excluded(model)
    response = _client(model.owner).get(_url(model), {"format": "json"})
    rows = json.loads(read_stream(response))
    assert [r["status"] for r in rows] == ["graded", "missed_lock"]
    first = rows[0]
    assert first["home_points"] == 30
    assert first["away_points"] == 20
    assert first["lock_line_spread"] == -7.0
    assert first["lock_line_favorite"] == "home"
    assert first["su_correct"] is True
    assert first["pick"] == graded.game.home_team_season.team.school
    assert rows[1]["pick"] is None
    assert rows[1]["su_correct"] is None


def test_filters_match_the_page() -> None:
    """Week and result filters narrow the graded rows; only week narrows the rest."""
    model = PredictiveModelFactory.create()
    first = _graded(model, week=1, correct=True)
    _graded(model, week=2, correct=False)
    _excluded(model, week=2)
    client = _client(model.owner)
    wrong = json.loads(
        read_stream(client.get(_url(model), {"outcome": "incorrect", "format": "json"}))
    )
    assert [r["status"] for r in wrong] == ["graded", "missed_lock"]
    assert [r["su_correct"] for r in wrong] == [False, None]
    week = week_value(first.game.season_id, first.game.season_type, 1)
    one_week = json.loads(
        read_stream(client.get(_url(model), {"week": week, "format": "json"}))
    )
    assert [r["week"] for r in one_week] == [1]
    assert (
        f"-{first.game.season_id}-"
        in client.get(_url(model), {"week": week})["Content-Disposition"]
    )


def test_stale_filter_values_are_ignored() -> None:
    """A bad week or result does not raise."""
    model = PredictiveModelFactory.create()
    _graded(model)
    response = _client(model.owner).get(_url(model), {"week": "zzz", "outcome": "x"})
    assert response.status_code == 200
    assert len(list(csv.reader(io.StringIO(read_stream(response))))) == 2


def test_query_count_does_not_grow_with_rows() -> None:
    """Rows stream from one iterator query, however many games there are."""
    model = PredictiveModelFactory.create()
    client = _client(model.owner)
    _graded(model)
    read_stream(client.get(_url(model)))  # warm per-process caches
    with CaptureQueriesContext(connection) as small:
        read_stream(client.get(_url(model)))
    for week in range(2, 12):
        _graded(model, week=week)
    with CaptureQueriesContext(connection) as large:
        body = read_stream(client.get(_url(model)))
    assert len(body.splitlines()) == 12
    assert len(large) == len(small)
