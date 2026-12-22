"""Tests for the lock sweep, on a frozen clock."""

import threading
from datetime import timedelta
from unittest import mock

import pytest
import time_machine
from django.db import connection
from django.urls import reverse

from accounts.models import Notification, NotificationKind
from core.tests.support.clock import frozen_clock
from predictions.models import MissedLock, Pick, PredictiveModel
from predictions.services import picks as picks_service
from predictions.services.lock_sweep import record_missed_locks, run_lock_sweep
from predictions.tests.factories import PredictiveModelFactory
from predictions.tests.support_locks import KICKOFF, LEAD, upcoming, world
from stats.models import Game

pytestmark = pytest.mark.django_db

SECOND = timedelta(seconds=1)


def _picked(model: PredictiveModel, game: Game) -> bool:
    """Return whether the model has a pick (or no_pick) row for the game."""
    return Pick.objects.filter(model=model, game=game).exists()


def test_sweep_waits_for_the_window_then_locks_at_its_opening() -> None:
    """One second before the window nothing happens; at its opening the pick is made."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF - LEAD - SECOND) as clock:
        before = run_lock_sweep()
        assert not _picked(model, game)
        assert before.picks == 0
        clock.move_to(KICKOFF - LEAD)
        opened = run_lock_sweep()
    assert opened.picks == 1
    assert _picked(model, game)
    model.refresh_from_db()
    assert model.is_locked


def test_sweep_still_locks_one_second_before_kickoff() -> None:
    """A game the sweep first sees a second before kickoff is still locked."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF - SECOND):
        summary = run_lock_sweep()
    assert summary.picks == 1
    assert _picked(model, game)
    assert not MissedLock.objects.exists()


def test_sweep_at_kickoff_makes_no_pick_and_records_a_missed_lock() -> None:
    """At the kickoff itself the window is closed: no pick, and the miss is recorded."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF):
        summary = run_lock_sweep()
    assert summary.picks == 0
    assert summary.missed == 1
    assert not _picked(model, game)
    missed = MissedLock.objects.get()
    assert (missed.model, missed.game, missed.deadline) == (model, game, KICKOFF)


def test_pick_is_refused_if_the_clock_passes_kickoff_during_the_run() -> None:
    """The transaction rechecks the real clock, not the sweep's start time."""
    fixture, model = world()
    game = upcoming(fixture)
    summary = run_lock_sweep(now=KICKOFF - SECOND, clock=lambda: KICKOFF)
    assert summary.picks == 0
    assert not _picked(model, game)
    assert MissedLock.objects.filter(model=model, game=game).exists()


def test_a_missed_lock_is_final_even_if_the_kickoff_moves_later() -> None:
    """After a miss the game is never picked, so grading can leave it out for good."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF) as clock:
        run_lock_sweep()
        Game.objects.filter(pk=game.pk).update(start_date=KICKOFF + timedelta(hours=3))
        clock.shift(timedelta(minutes=5))
        run_lock_sweep()
    assert not _picked(model, game)
    assert MissedLock.objects.filter(model=model).count() == 1


def test_a_game_moved_earlier_than_the_clock_is_not_picked() -> None:
    """The row is reread in the transaction, so a kickoff moved earlier is honoured."""
    fixture, model = world()
    game = upcoming(fixture)
    real_eligible = picks_service.eligible_games

    def move_then_return(*args: object, **kwargs: object) -> list[Game]:
        """Find the game, then let a sync move its kickoff into the past."""
        found = real_eligible(*args, **kwargs)  # ty: ignore[invalid-argument-type]  # forwarding test arguments
        Game.objects.filter(pk=game.pk).update(start_date=KICKOFF - 2 * LEAD)
        return found

    with (
        frozen_clock(KICKOFF - timedelta(minutes=30)),
        mock.patch.object(picks_service, "eligible_games", move_then_return),
    ):
        summary = run_lock_sweep()
    assert summary.picks == 0
    assert not _picked(model, game)


def test_tbd_game_locks_before_the_start_of_its_date() -> None:
    """A game with no kickoff time locks at the start of its UTC date minus the lead."""
    fixture, model = world()
    # Placeholder time of day 03:30 UTC; the date, Sept 6, is what counts.
    placeholder = KICKOFF.replace(hour=3, minute=30)
    day_start = placeholder.replace(hour=0, minute=0)
    game = upcoming(fixture, start_date=placeholder, start_time_tbd=True)
    with frozen_clock(day_start - LEAD - SECOND) as clock:
        run_lock_sweep()
        assert not _picked(model, game)
        clock.move_to(day_start - LEAD)
        run_lock_sweep()
        assert _picked(model, game)


def test_tbd_game_not_locked_by_its_date_is_missed() -> None:
    """Once the date has begun, a TBD game with no pick is a missed lock."""
    fixture, _ = world()
    placeholder = KICKOFF.replace(hour=3, minute=30)
    game = upcoming(fixture, start_date=placeholder, start_time_tbd=True)
    with frozen_clock(placeholder.replace(hour=0, minute=0)):
        summary = run_lock_sweep()
    assert summary.picks == 0
    assert MissedLock.objects.get().game == game


def test_second_sweep_does_nothing() -> None:
    """Running the sweep again makes no new pick and no duplicate record."""
    fixture, _ = world()
    upcoming(fixture)
    with frozen_clock(KICKOFF - timedelta(minutes=30)):
        first = run_lock_sweep()
        second = run_lock_sweep()
    assert (first.picks, second.picks) == (1, 0)
    assert Pick.objects.count() == 1


def test_stale_candidate_list_yields_one_pick() -> None:
    """A sweep that found the game before another made its pick adds nothing."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF - timedelta(minutes=30)):
        stale = picks_service.eligible_games(
            model, KICKOFF - timedelta(minutes=30), KICKOFF
        )
        assert [g.pk for g in stale] == [game.pk]
        run_lock_sweep()
        with mock.patch.object(picks_service, "eligible_games", return_value=stale):
            second = run_lock_sweep()
    assert second.picks == 0
    assert Pick.objects.filter(model=model, game=game).count() == 1


@pytest.mark.django_db(transaction=True)
def test_two_concurrent_sweeps_produce_one_pick() -> None:
    """Two sweeps racing on the same game create exactly one pick."""
    fixture, model = world()
    game = upcoming(fixture)
    start = threading.Barrier(2)
    errors: list[BaseException] = []

    def sweep() -> None:
        """Run one sweep on its own connection once both threads are ready."""
        try:
            start.wait(timeout=10)
            with time_machine.travel(KICKOFF - timedelta(minutes=30), tick=False):
                run_lock_sweep()
        except BaseException as exc:
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=sweep) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not errors
    assert Pick.objects.filter(model=model, game=game).count() == 1
    assert not MissedLock.objects.exists()


def test_retired_models_are_skipped() -> None:
    """A retired model neither picks nor accumulates missed locks."""
    fixture, model = world()
    game = upcoming(fixture)
    PredictiveModel.objects.filter(pk=model.pk).update(retired_at=KICKOFF - 5 * LEAD)
    with frozen_clock(KICKOFF):
        summary = run_lock_sweep()
    assert summary.models == 0
    assert not _picked(model, game)
    assert not MissedLock.objects.exists()


def test_games_before_the_model_existed_are_not_missed() -> None:
    """A game that kicked off before the model was made is not tracked, so not missed."""
    fixture, model = world()
    upcoming(fixture, start_date=model.created_at - timedelta(days=1))
    with frozen_clock(KICKOFF):
        assert record_missed_locks(model, KICKOFF) == 0


def test_cancelled_and_picked_games_are_not_missed() -> None:
    """Only games that should have been picked and were not are recorded."""
    fixture, model = world()
    upcoming(fixture, cancelled=True)
    upcoming(fixture, home="Bravo", away="Charlie")
    with frozen_clock(KICKOFF - timedelta(minutes=10)):
        run_lock_sweep()
    with frozen_clock(KICKOFF + timedelta(hours=1)):
        assert record_missed_locks(model, KICKOFF + timedelta(hours=1)) == 0
    assert Pick.objects.count() == 1


def test_one_failing_model_does_not_stop_the_others() -> None:
    """A model whose pick run raises is counted, and the next model still locks."""
    fixture, first = world()
    second = PredictiveModelFactory.create(
        config_snapshot=first.config_snapshot, config_hash=first.config_hash
    )
    game = upcoming(fixture)
    real = picks_service.generate_picks

    def flaky(model: PredictiveModel, **kwargs: object):  # noqa: ANN202  # wraps the real return type
        """Fail for the first model only."""
        if model.pk == first.pk:
            raise RuntimeError("boom")
        return real(model, **kwargs)  # ty: ignore[invalid-argument-type]  # forwarding test arguments

    with (
        frozen_clock(KICKOFF - timedelta(minutes=30)),
        mock.patch("predictions.services.lock_sweep.generate_picks", flaky),
    ):
        summary = run_lock_sweep()
    assert summary.failed_models == 1
    assert _picked(second, game)
    assert not _picked(first, game)


def test_a_missed_lock_notifies_the_model_owner_once() -> None:
    """The owner hears about the misses of one sweep in a single notification."""
    fixture, model = world()
    upcoming(fixture)
    with frozen_clock(KICKOFF):
        run_lock_sweep()
    note = Notification.objects.get()
    assert note.recipient == model.owner
    assert note.kind == NotificationKind.MISSED_LOCK
    assert note.link == (
        reverse("predictions:model", args=[model.slug]) + "?tab=activity"
    )
