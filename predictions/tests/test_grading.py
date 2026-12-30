"""Tests for per-pick grading, re-grading and exclusions (E9-02)."""

from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from predictions.models import (
    AuditEventKind,
    ExclusionReason,
    GradeAuditEvent,
    GradedScore,
    GradeResult,
    ModelAuditEvent,
    NoPickReason,
    PickStatus,
)
from predictions.services.grading import grade_game, rank_favorite
from predictions.services.grading_queue import games_needing_grading, grade_games
from predictions.services.score_hash import final_score_hash
from predictions.tests.factories import MissedLockFactory, PickFactory
from stats.models import Game
from stats.tests.factories import GameFactory, PollFactory

pytestmark = pytest.mark.django_db


def _final(home: int = 30, away: int = 20) -> Game:
    """Return a completed game with the given score."""
    return GameFactory.create(completed=True, home_points=home, away_points=away)


def _grade(game: Game) -> None:
    """Grade ``game`` at its current score."""
    game.refresh_from_db()
    score_hash = final_score_hash(game)
    assert score_hash is not None
    grade_game(game, score_hash)


def test_correct_home_pick_has_every_metric() -> None:
    """A home pick on a home win records margin, error, Brier and log loss."""
    game = _final(30, 20)
    pick = PickFactory.create(game=game, margin=8.5, home_win_probability=0.75)
    _grade(game)
    result = GradeResult.objects.get(pick=pick)
    assert result.exclusion_reason == ""
    assert (result.home_points, result.away_points) == (30, 20)
    assert result.actual_margin == 10
    assert result.su_correct is True
    assert result.abs_margin_error == pytest.approx(1.5)
    assert result.brier == pytest.approx(0.0625)
    assert result.log_loss == pytest.approx(0.2877, abs=1e-4)
    assert result.score_hash == final_score_hash(game)


def test_wrong_pick_is_incorrect() -> None:
    """A home pick on an away win is not correct and has a large Brier."""
    game = _final(10, 24)
    pick = PickFactory.create(game=game, home_win_probability=0.8)
    _grade(game)
    result = GradeResult.objects.get(pick=pick)
    assert result.su_correct is False
    assert result.actual_margin == -14
    assert result.brier == pytest.approx(0.64)


def test_vegas_fields_come_from_the_line_copied_to_the_pick() -> None:
    """The favorite, close-game flag and agreement use the locked line."""
    game = _final(17, 24)  # away won
    agree = PickFactory.create(
        game=game, pick_home=False, line_spread=Decimal("3.5"), line_favorite="away"
    )
    disagree = PickFactory.create(
        game=game, pick_home=True, line_spread=Decimal("3.5"), line_favorite="away"
    )
    _grade(game)
    a = GradeResult.objects.get(pick=agree)
    d = GradeResult.objects.get(pick=disagree)
    assert a.vegas_favorite_home is False
    assert a.vegas_favorite_won is True
    assert a.agreed_with_vegas is True
    assert a.close_game is True
    assert d.agreed_with_vegas is False
    assert d.su_correct is False


def test_missing_line_leaves_vegas_fields_empty() -> None:
    """With no line at lock time Vegas and close-game flags are null."""
    game = _final()
    pick = PickFactory.create(game=game)
    _grade(game)
    result = GradeResult.objects.get(pick=pick)
    assert result.vegas_favorite_home is None
    assert result.vegas_favorite_won is None
    assert result.agreed_with_vegas is None
    assert result.close_game is None


def test_big_spread_is_not_a_close_game() -> None:
    """A spread over a touchdown is not close."""
    game = _final()
    pick = PickFactory.create(
        game=game, line_spread=Decimal("-14"), line_favorite="home"
    )
    _grade(game)
    assert GradeResult.objects.get(pick=pick).close_game is False


def test_poll_picks_use_the_ranks_copied_to_the_pick() -> None:
    """AP and CFP picks come from the stored ranks; unranked polls make no call."""
    game = _final(10, 20)  # away won
    pick = PickFactory.create(
        game=game,
        ap_poll=PollFactory.create(season=game.season),
        home_ap_rank=5,
        away_ap_rank=None,
        cfp_poll=PollFactory.create(season=game.season, poll_type="cfp"),
        home_cfp_rank=None,
        away_cfp_rank=None,
    )
    _grade(game)
    result = GradeResult.objects.get(pick=pick)
    assert result.ap_pick_home is True
    assert result.ap_pick_won is False
    assert result.cfp_pick_home is None
    assert result.cfp_pick_won is None


@pytest.mark.parametrize(
    ("home", "away", "expected"),
    [
        (None, None, None),
        (3, None, True),
        (None, 3, False),
        (2, 9, True),
        (9, 2, False),
    ],
)
def test_rank_favorite(
    home: int | None, away: int | None, expected: bool | None
) -> None:
    """The better-ranked side is favored; ranked beats unranked."""
    assert rank_favorite(home, away) is expected


def test_no_pick_is_recorded_as_excluded() -> None:
    """A no_pick row gets an excluded result with its reason."""
    game = _final()
    pick = PickFactory.create(
        game=game,
        status=PickStatus.NO_PICK,
        no_pick_reason=NoPickReason.BOTH_UNSCORED,
        margin=None,
        pick_home=None,
        home_win_probability=None,
    )
    _grade(game)
    result = GradeResult.objects.get(pick=pick)
    assert result.exclusion_reason == ExclusionReason.NO_PICK
    assert result.su_correct is None
    assert result.brier is None
    assert result.home_points == 30


def test_missed_lock_without_a_pick_is_recorded() -> None:
    """A missed lock gets an excluded result with no pick attached."""
    game = _final()
    PickFactory.create(game=game)
    lock = MissedLockFactory.create(game=game)
    _grade(game)
    result = GradeResult.objects.get(model=lock.model, game=game)
    assert result.pick is None
    assert result.exclusion_reason == ExclusionReason.MISSED_LOCK


def test_pick_behind_a_missed_lock_is_excluded() -> None:
    """A pick that exists despite a missed lock is excluded, not graded."""
    game = _final()
    pick = PickFactory.create(game=game)
    MissedLockFactory.create(model=pick.model, game=game)
    _grade(game)
    assert GradeResult.objects.get(pick=pick).exclusion_reason == "missed_lock"


def test_tied_game_is_voided() -> None:
    """A tie has no winner, so its picks are excluded as voided."""
    game = _final(21, 21)
    pick = PickFactory.create(game=game)
    _grade(game)
    assert GradeResult.objects.get(pick=pick).exclusion_reason == ExclusionReason.VOIDED


def test_grading_twice_gives_identical_rows() -> None:
    """A second run changes nothing and writes no audit event."""
    game = _final()
    PickFactory.create(game=game)
    _grade(game)
    first = list(GradeResult.objects.values())
    _grade(game)
    assert list(GradeResult.objects.values()) == first
    assert GradeAuditEvent.objects.count() == 0


def test_changed_score_regrades_and_writes_an_audit_event() -> None:
    """A corrected score flips the result, keeps one row and logs the change."""
    game = _final(30, 20)
    pick = PickFactory.create(game=game)
    grade_games([game.pk])
    assert GradeResult.objects.get(pick=pick).su_correct is True
    Game.objects.filter(pk=game.pk).update(home_points=10, away_points=20)
    assert games_needing_grading(game.season_id, [game.week]) == [game.pk]
    grade_games([game.pk])
    result = GradeResult.objects.get(pick=pick)
    assert GradeResult.objects.count() == 1
    assert result.su_correct is False
    assert result.actual_margin == -10
    event = GradeAuditEvent.objects.get()
    assert (event.previous_home_points, event.previous_away_points) == (30, 20)
    assert (event.new_home_points, event.new_away_points) == (10, 20)
    assert event.results_regraded == 1
    assert event.previous_score_hash != event.new_score_hash
    assert GradedScore.objects.get(game=game).score_hash == event.new_score_hash


def test_regrade_to_a_tie_clears_old_metrics() -> None:
    """A score corrected to a tie turns a graded row into a voided one."""
    game = _final(30, 20)
    pick = PickFactory.create(game=game)
    grade_games([game.pk])
    Game.objects.filter(pk=game.pk).update(home_points=20)
    grade_games([game.pk])
    result = GradeResult.objects.get(pick=pick)
    assert result.exclusion_reason == "voided"
    assert result.su_correct is None
    assert result.brier is None


def test_games_with_only_exclusions_are_selected() -> None:
    """A game with only a no_pick or only a missed lock is still graded."""
    no_pick_game = _final()
    PickFactory.create(
        game=no_pick_game,
        status=PickStatus.NO_PICK,
        no_pick_reason=NoPickReason.HOME_UNSCORED,
        margin=None,
        pick_home=None,
        home_win_probability=None,
    )
    lock_game = GameFactory.create(
        season=no_pick_game.season, completed=True, home_points=3, away_points=0
    )
    MissedLockFactory.create(game=lock_game)
    needed = games_needing_grading(no_pick_game.season_id, [1])
    assert needed == sorted([no_pick_game.pk, lock_game.pk])


def _grading_queries(models: int) -> tuple[int, int]:
    """Return the queries to grade, then re-grade, a game with ``models`` of each row.

    Each count of ``models`` gives that many picks and that many missed locks.
    """
    game = _final(30, 20)
    PickFactory.create_batch(models, game=game)
    MissedLockFactory.create_batch(models, game=game)
    with CaptureQueriesContext(connection) as first:
        _grade(game)
    Game.objects.filter(pk=game.pk).update(home_points=10)
    with CaptureQueriesContext(connection) as again:
        _grade(game)
    assert GradeResult.objects.filter(game=game, su_correct=False).count() == models
    assert (
        ModelAuditEvent.objects.filter(game=game, kind=AuditEventKind.REGRADED).count()
        == 2 * models
    )
    return len(first), len(again)


def test_grading_queries_do_not_grow_with_models() -> None:
    """Grading and re-grading cost the same for one model or several (#888)."""
    assert _grading_queries(1) == _grading_queries(4)
