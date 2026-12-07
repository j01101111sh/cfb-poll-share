"""Tests for the lock sweep task, its schedule and the backup per-game tasks."""

from datetime import timedelta
from typing import Any

import pytest

from core.services.schedules import Every, load_recurring_jobs
from core.tests.support.clock import frozen_clock
from predictions.models import Pick
from predictions.services.lock_tasks import schedule_backup_lock, schedule_backup_locks
from predictions.tasks.lock_game import lock_game
from predictions.tasks.lock_sweep import lock_sweep
from predictions.tests.support_locks import KICKOFF, LEAD, upcoming, world
from rankings.tests.support_results import SEASON
from stats.signals import kickoff_changed, sync_completed
from stats.tests.factories import GameFactory, KickoffChangeFactory, SyncRunFactory

pytestmark = pytest.mark.django_db

EARLY = KICKOFF - timedelta(days=2)


def test_sweep_is_a_recurring_job_on_the_configured_interval() -> None:
    """The scheduler loads the sweep, every LOCK_SWEEP_INTERVAL_MINUTES."""
    job = load_recurring_jobs()["predictions.lock_sweep"]
    assert job.task is lock_sweep
    assert job.schedule == Every(timedelta(minutes=5))


def test_sweep_task_locks_picks() -> None:
    """Running the task makes the picks for games in their window."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF - timedelta(minutes=10)):
        lock_sweep.enqueue()
    assert Pick.objects.filter(model=model, game=game).exists()


def test_lock_game_task_runs_the_sweep_when_due_and_not_before() -> None:
    """A backup task only acts on windows that are open when it runs."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF - LEAD - timedelta(seconds=1)) as clock:
        lock_game.enqueue(game_id=game.pk)
        assert not Pick.objects.exists()
        clock.move_to(KICKOFF - LEAD)
        lock_game.enqueue(game_id=game.pk)
        lock_game.enqueue(game_id=game.pk)
    assert Pick.objects.filter(model=model, game=game).count() == 1


def test_backup_task_is_deferred_to_the_window_opening(
    enqueued_tasks: list[Any],
) -> None:
    """A game whose window has not opened gets a task that waits for it."""
    fixture, _ = world()
    game = upcoming(fixture)
    assert schedule_backup_lock(game, now=EARLY)
    (queued,) = enqueued_tasks
    assert queued.task.run_after == KICKOFF - LEAD
    assert queued.args == []
    assert queued.kwargs == {"game_id": game.pk}


def test_no_backup_task_once_the_window_is_open_or_the_game_is_over(
    enqueued_tasks: list[Any],
) -> None:
    """The sweep owns open windows; finished and cancelled games need nothing."""
    fixture, _ = world()
    open_game = upcoming(fixture)
    done = upcoming(fixture, completed=True)
    cancelled = upcoming(fixture, cancelled=True)
    assert not schedule_backup_lock(open_game, now=KICKOFF - LEAD)
    assert not schedule_backup_lock(done, now=EARLY)
    assert not schedule_backup_lock(cancelled, now=EARLY)
    assert not enqueued_tasks


def test_backup_tasks_for_a_season_stay_inside_the_horizon(
    enqueued_tasks: list[Any],
) -> None:
    """Only games within the next 8 days are queued after a sync."""
    fixture, _ = world()
    soon = upcoming(fixture)
    GameFactory.create(
        season_id=SEASON,
        week=9,
        start_date=KICKOFF + timedelta(days=30),
        home_team_season=fixture.teams["Alpha"],
        away_team_season=fixture.teams["Charlie"],
    )
    assert schedule_backup_locks(SEASON, now=EARLY) == 1
    assert enqueued_tasks[0].kwargs == {"game_id": soon.pk}


def test_backend_without_defer_queues_nothing() -> None:
    """The immediate backend cannot defer, so the sweep alone covers locking."""
    fixture, _ = world()
    game = upcoming(fixture)
    assert not schedule_backup_lock(game, now=EARLY)


def test_finished_sync_queues_backup_tasks(enqueued_tasks: list[Any]) -> None:
    """A completed non-status sync queues tasks for the season's upcoming games."""
    fixture, _ = world()
    upcoming(fixture)
    run = SyncRunFactory.create(season=SEASON)
    with frozen_clock(EARLY):
        sync_completed.send(sender=type(run), run=run, season=SEASON, weeks=[2])
    assert len(enqueued_tasks) == 1


def test_status_sync_does_not_queue_backup_tasks(enqueued_tasks: list[Any]) -> None:
    """The 30-minute status syncs would flood the queue, so they are ignored."""
    fixture, _ = world()
    upcoming(fixture)
    run = SyncRunFactory.create(season=SEASON, kind="status")
    with frozen_clock(EARLY):
        sync_completed.send(sender=type(run), run=run, season=SEASON, weeks=[2])
    assert not enqueued_tasks


def test_moved_kickoff_queues_a_task_for_the_new_time(
    enqueued_tasks: list[Any],
) -> None:
    """A kickoff change re-times the backup task to the new window."""
    fixture, _ = world()
    game = upcoming(fixture, start_date=KICKOFF + timedelta(hours=2))
    change = KickoffChangeFactory.create(game=game)
    with frozen_clock(EARLY):
        kickoff_changed.send(sender=type(game), game=game, change=change)
    assert enqueued_tasks[0].task.run_after == KICKOFF + timedelta(hours=2) - LEAD
