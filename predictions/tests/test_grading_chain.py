"""Tests for chaining grading to completed syncs (E9-01)."""

import threading
from unittest.mock import patch

import pytest
from django.db import close_old_connections, connection, transaction

from predictions.models import GradedScore, ModelWeekSummary, Pick
from predictions.receivers import enqueue_grading
from predictions.services import grading_queue
from predictions.services.grading_queue import (
    games_needing_grading,
    grade_game_ids,
    grade_games,
)
from predictions.services.score_hash import final_score_hash
from predictions.tasks.grade_games import grade_games as grade_games_task
from predictions.tests.factories import MissedLockFactory, PickFactory
from stats.models import Game, SyncRun
from stats.signals import sync_completed
from stats.tests.factories import GameFactory, SyncRunFactory

pytestmark = pytest.mark.django_db


def _final_game(home: int = 30, away: int = 20) -> Game:
    """Return a completed game with a pick on it."""
    game = GameFactory.create(completed=True, home_points=home, away_points=away)
    PickFactory.create(game=game)
    return game


def _announce(run: SyncRun) -> None:
    """Send ``sync_completed`` for ``run`` the way the orchestrator does."""
    sync_completed.send_robust(
        sender=SyncRun, run=run, season=run.season, weeks=list(run.weeks_touched)
    )


def test_hash_is_none_without_a_final_score() -> None:
    """Unplayed, cancelled and score-less games have no hash."""
    assert final_score_hash(GameFactory.create()) is None
    assert (
        final_score_hash(
            GameFactory.create(completed=True, cancelled=True, home_points=1)
        )
        is None
    )
    assert final_score_hash(GameFactory.create(completed=True)) is None


def test_hash_changes_with_the_score() -> None:
    """A corrected score gives a different hash."""
    a = GameFactory.build(completed=True, home_points=3, away_points=0)
    b = GameFactory.build(completed=True, home_points=3, away_points=7)
    assert final_score_hash(a) != final_score_hash(b)


def test_new_final_game_needs_grading() -> None:
    """A final game with a pick and no ledger row is selected."""
    game = _final_game()
    assert games_needing_grading(game.season_id, [game.week]) == [game.pk]


def test_only_touched_weeks_are_considered() -> None:
    """A game in a week the sync did not touch is left alone."""
    game = _final_game()
    assert games_needing_grading(game.season_id, [game.week + 1]) == []
    assert games_needing_grading(game.season_id, []) == []


def test_unfinal_and_unpicked_games_are_skipped() -> None:
    """Unplayed games, cancelled games and games without a real pick are skipped."""
    unplayed = GameFactory.create()
    PickFactory.create(game=unplayed)
    cancelled = GameFactory.create(completed=True, cancelled=True)
    PickFactory.create(game=cancelled)
    GameFactory.create(completed=True, home_points=1, away_points=0)
    assert games_needing_grading(unplayed.season_id, [1]) == []


def test_game_without_a_pick_is_not_selected() -> None:
    """A final game nobody picked has nothing to grade."""
    picked = _final_game()
    GameFactory.create(
        completed=True, home_points=1, away_points=0, season=picked.season
    )
    assert games_needing_grading(picked.season_id, [1]) == [picked.pk]


def test_graded_game_is_not_selected_again() -> None:
    """Once graded at the current score the game is left out."""
    game = _final_game()
    assert grade_games([game.pk]) == 1
    assert games_needing_grading(game.season_id, [game.week]) == []
    assert grade_games([game.pk]) == 0


def test_refresh_can_be_left_to_the_caller() -> None:
    """With ``refresh`` off a game is graded but its summaries are not written."""
    game = _final_game()
    assert grade_game_ids([game.pk], refresh=False) == [game.pk]
    assert GradedScore.objects.filter(game=game).exists()
    assert not ModelWeekSummary.objects.exists()
    other = _final_game()
    assert grade_game_ids([other.pk]) == [other.pk]
    assert ModelWeekSummary.objects.exists()


def test_changed_score_is_selected_and_regraded() -> None:
    """A corrected final score makes the game due again and updates the ledger."""
    game = _final_game()
    grade_games([game.pk])
    first = GradedScore.objects.get(game=game).score_hash
    Game.objects.filter(pk=game.pk).update(home_points=31)
    assert games_needing_grading(game.season_id, [game.week]) == [game.pk]
    assert grade_games([game.pk]) == 1
    assert GradedScore.objects.get(game=game).score_hash != first


def test_completed_sync_enqueues_one_task() -> None:
    """A succeeded run enqueues grading for the games that need it."""
    game = _final_game()
    run = SyncRunFactory.create(season=game.season_id, weeks_touched=[game.week])
    with patch("predictions.receivers.grade_games") as task:
        _announce(run)
    task.enqueue.assert_called_once_with(game_ids=[game.pk])


def test_nothing_enqueued_when_nothing_changed() -> None:
    """A sync that touched no finished, ungraded game enqueues nothing."""
    game = _final_game()
    grade_games([game.pk])
    run = SyncRunFactory.create(season=game.season_id, weeks_touched=[game.week])
    with patch("predictions.receivers.grade_games") as task:
        _announce(run)
    task.enqueue.assert_not_called()


@pytest.mark.parametrize("status", [SyncRun.Status.FAILED, SyncRun.Status.RUNNING])
def test_unsuccessful_run_enqueues_nothing(status: str) -> None:
    """A failed or unfinished run never starts grading, even if announced."""
    game = _final_game()
    run = SyncRunFactory.create(
        season=game.season_id, weeks_touched=[game.week], status=status
    )
    with patch("predictions.receivers.grade_games") as task:
        enqueue_grading(SyncRun, run=run)
    task.enqueue.assert_not_called()


def test_receiver_ignores_a_signal_without_a_run() -> None:
    """A malformed signal neither raises nor enqueues."""
    with patch("predictions.receivers.grade_games") as task:
        enqueue_grading(SyncRun)
    task.enqueue.assert_not_called()


def test_task_grades_the_given_games() -> None:
    """Running the task body records the score as graded."""
    game = _final_game()
    grade_games_task.func(game_ids=[game.pk])
    assert GradedScore.objects.filter(game=game).exists()


def test_game_held_by_another_task_is_skipped() -> None:
    """A game whose advisory lock is held elsewhere is not graded by this task."""
    game = _final_game()
    with patch.object(grading_queue, "_try_game_lock", return_value=False):
        assert grade_games([game.pk]) == 0
    assert not GradedScore.objects.filter(game=game).exists()


@pytest.mark.django_db(transaction=True)
def test_advisory_lock_excludes_a_second_session() -> None:
    """While one transaction holds a game's lock, another session cannot take it."""
    results: list[bool] = []

    def other_session() -> None:
        """Try to take the lock from a second connection."""
        try:
            with transaction.atomic():
                results.append(grading_queue._try_game_lock(42))
        finally:
            connection.close()

    with transaction.atomic():
        assert grading_queue._try_game_lock(42)
        thread = threading.Thread(target=other_session)
        thread.start()
        thread.join()
    close_old_connections()
    assert results == [False]


def test_pick_with_a_missed_lock_is_not_graded() -> None:
    """A game whose only pick belongs to a model that missed its lock is skipped."""
    game = _final_game()
    pick = Pick.objects.get(game=game)
    MissedLockFactory.create(model=pick.model, game=game)
    assert games_needing_grading(game.season_id, [game.week]) == []
