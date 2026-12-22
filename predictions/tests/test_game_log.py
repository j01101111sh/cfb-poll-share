"""Tests for the graded game log (E10-03)."""

from decimal import Decimal
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import ExclusionReason, GradeResult, PredictiveModel
from predictions.services.game_log import (
    GameLog,
    GameLogFilters,
    Outcome,
    build_game_log,
    parse_week,
    week_value,
)
from predictions.tests.factories import (
    GradeResultFactory,
    MissedLockFactory,
    PickFactory,
    PredictiveModelFactory,
)
from stats.models import Game
from stats.tests.factories import GameFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


def _graded(
    model: PredictiveModel,
    *,
    week: int = 1,
    correct: bool = True,
    close: bool = False,
    agreed: bool | None = True,
    line: str | None = "-7.0",
) -> GradeResult:
    """Create a graded result for ``model`` in ``week``."""
    game = GameFactory.create(week=week, completed=True, home_points=30, away_points=20)
    pick = PickFactory.create(
        model=model,
        game=game,
        line_spread=Decimal(line) if line is not None else None,
        line_favorite="home" if line is not None else "",
    )
    return GradeResultFactory.create(
        pick=pick, su_correct=correct, close_game=close, agreed_with_vegas=agreed
    )


def _excluded(model: PredictiveModel, reason: ExclusionReason) -> GradeResult:
    """Create an excluded result for ``model``."""
    game = GameFactory.create(completed=True, home_points=30, away_points=20)
    pick = (
        None
        if reason == ExclusionReason.MISSED_LOCK
        else PickFactory.create(model=model, game=game)
    )
    if reason == ExclusionReason.MISSED_LOCK:
        MissedLockFactory.create(model=model, game=game)
    return GradeResult.objects.create(
        model=model,
        game=game,
        pick=pick,
        exclusion_reason=reason,
        score_hash="0" * 64,
    )


def _log(
    model: PredictiveModel,
    *,
    week: tuple[int, str, int] | None = None,
    outcome: Outcome = "",
    close_only: bool = False,
    disagree_only: bool = False,
) -> GameLog:
    """Build the log for ``model`` with the given filters."""
    filters = GameLogFilters(
        week=week, outcome=outcome, close_only=close_only, disagree_only=disagree_only
    )
    return build_game_log(model, filters, page=None, excluded_page=None)


def test_graded_row_shows_pick_margin_line_final_and_flags() -> None:
    """A row has the week, matchup, pick, margin, line, score and badges."""
    model = PredictiveModelFactory.create()
    _graded(model, close=True, agreed=False)
    [row] = _log(model).graded_table.rows
    values = [cell.value for cell in row]
    assert str(values[0]).endswith("W1")
    assert " at " in str(values[1])
    assert values[3] == "+8.5"
    assert str(values[4]).endswith("-7")
    assert "30" in str(values[5])
    assert "20" in str(values[5])
    flags = str(values[6])
    assert "SU correct" in flags
    assert "Close game" in flags
    assert "Vegas disagreement" in flags


def test_missing_line_is_labelled() -> None:
    """A pick made with no line shows "No line", not a number."""
    model = PredictiveModelFactory.create()
    _graded(model, line=None)
    [row] = _log(model).graded_table.rows
    assert row[4].value == "No line"


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({}, 4),
        ({"close_only": True}, 1),
        ({"disagree_only": True}, 1),
        ({"outcome": "correct"}, 3),
        ({"outcome": "incorrect"}, 1),
        ({"close_only": True, "disagree_only": True}, 0),
    ],
)
def test_filters_narrow_graded_rows(filters: dict[str, Any], expected: int) -> None:
    """Close, disagreement and result filters each narrow the graded table."""
    model = PredictiveModelFactory.create()
    _graded(model)
    _graded(model, close=True, agreed=True)
    _graded(model, agreed=False, correct=False)
    _graded(model)
    log = _log(model, **filters)
    assert log.graded.paginator.count == expected


def test_week_filter_applies_to_both_sections() -> None:
    """Choosing a week narrows graded and excluded games alike."""
    model = PredictiveModelFactory.create()
    one = _graded(model, week=1)
    _graded(model, week=2)
    _excluded(model, ExclusionReason.NO_PICK)
    week = (one.game.season_id, one.game.season_type, 1)
    log = _log(model, week=week)
    assert log.graded.paginator.count == 1
    assert log.excluded.paginator.count == 0


def test_excluded_games_list_their_reason() -> None:
    """No-pick, missed-lock and voided games are listed with the reason in words."""
    model = PredictiveModelFactory.create()
    for reason in (
        ExclusionReason.NO_PICK,
        ExclusionReason.MISSED_LOCK,
        ExclusionReason.VOIDED,
    ):
        _excluded(model, reason)
    log = _log(model, close_only=True)  # result filters never hide exclusions
    reasons = {str(row[2].value) for row in log.excluded_table.rows}
    assert reasons == {
        "The model made no pick",
        "The lock window was missed",
        "The game has no winner",
    }
    assert log.graded.paginator.count == 0


def test_other_models_results_are_not_shown() -> None:
    """The log never includes another model's rows."""
    model = PredictiveModelFactory.create()
    _graded(PredictiveModelFactory.create())
    assert _log(model).graded.paginator.count == 0


def test_week_value_round_trips_and_rejects_junk() -> None:
    """Week values parse back, and malformed ones are ignored."""
    assert parse_week(week_value(2025, "regular", 3)) == (2025, "regular", 3)
    assert parse_week("nonsense") is None
    assert parse_week("x-regular-3") is None


def test_pagination_splits_long_logs() -> None:
    """More than one page of graded games is paginated."""
    model = PredictiveModelFactory.create()
    for _ in range(27):
        _graded(model)
    log = _log(model)
    assert log.graded.paginator.num_pages == 2
    assert len(log.graded_table.rows) == 25


def _client(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=getattr(user, "username"), password=DEFAULT_PASSWORD)  # noqa: B009  # a User
    return client


def test_page_requires_sign_in() -> None:
    """Anonymous visitors are sent to sign in."""
    model = PredictiveModelFactory.create()
    response = Client().get(reverse("predictions:game-log", args=[model.slug]))
    assert response.status_code == 302


@pytest.mark.parametrize("who", ["owner", "other", "staff"])
def test_any_member_may_read_the_log(who: str) -> None:
    """The owner, another member and staff can all open it."""
    model = PredictiveModelFactory.create()
    _graded(model)
    user = (
        model.owner if who == "owner" else UserFactory.create(is_staff=(who == "staff"))
    )
    response = _client(user).get(reverse("predictions:game-log", args=[model.slug]))
    assert response.status_code == 200
    assert b"Graded picks (1)" in response.content


def test_unknown_slug_is_404_and_bad_filters_are_ignored() -> None:
    """A missing model is a 404; a stale filter value does not raise."""
    model = PredictiveModelFactory.create()
    client = _client(UserFactory.create())
    assert (
        client.get(reverse("predictions:game-log", args=["nope-v1"])).status_code == 404
    )
    url = reverse("predictions:game-log", args=[model.slug])
    assert client.get(url, {"week": "zzz", "outcome": "bogus"}).status_code == 200


def test_each_game_links_to_its_game_page() -> None:
    """Graded and excluded rows link the matchup, with or without a kickoff."""
    model = PredictiveModelFactory.create()
    graded = _graded(model)
    excluded = _excluded(model, ExclusionReason.MISSED_LOCK)
    Game.objects.filter(pk=graded.game_id).update(start_date=None, start_time_tbd=True)
    log = _log(model)
    for table, game_id in (
        (log.graded_table, graded.game_id),
        (log.excluded_table, excluded.game_id),
    ):
        [row] = table.rows
        assert f'href="{reverse("stats:game-page", args=[game_id])}"' in str(
            row[1].value
        )
