"""Tests for cancelled, postponed and moved games (E8-06), on a frozen clock."""

from datetime import timedelta

import pytest

from core.tests.support.clock import frozen_clock
from predictions.models import (
    ExclusionReason,
    GradeResult,
    MissedLock,
    Pick,
    PredictiveModel,
    VoidReason,
)
from predictions.receivers import enqueue_grading, requeue_lock_for_moved_game
from predictions.services.grading import grade_game
from predictions.services.grading_queue import games_needing_grading
from predictions.services.lock_sweep import run_lock_sweep
from predictions.services.schedule_changes import void_stale_picks
from predictions.services.score_hash import final_score_hash
from predictions.tests.factories import GradedScoreFactory
from predictions.tests.support_locks import KICKOFF, LEAD, upcoming, world
from stats.models import Game, SyncRun
from stats.tests.factories import SyncRunFactory

pytestmark = pytest.mark.django_db

HOUR = timedelta(hours=1)


def _locked() -> tuple[PredictiveModel, Game]:
    """Lock a model's pick for a game, then return both (clock at the lock)."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF - LEAD):
        run_lock_sweep()
    assert Pick.objects.get(model=model, game=game).locked_deadline == KICKOFF
    return model, game


def _move(game: Game, start_date: object) -> None:
    """Change a game's kickoff the way a sync does, without the model layer."""
    Game.objects.filter(pk=game.pk).update(start_date=start_date)


def test_cancelled_game_voids_its_pick() -> None:
    """A game cancelled after locking voids the pick and keeps its numbers."""
    model, game = _locked()
    Game.objects.filter(pk=game.pk).update(cancelled=True)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        assert void_stale_picks() == 1
    pick = Pick.objects.get(model=model, game=game)
    assert pick.void_reason == VoidReason.CANCELLED
    assert pick.voided_at is not None
    assert pick.margin is not None


def test_game_dropped_from_the_feed_voids_its_pick() -> None:
    """An unfinished game the feed no longer returns voids the pick."""
    model, game = _locked()
    Game.objects.filter(pk=game.pk).update(missing_from_feed=True)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        void_stale_picks()
    assert Pick.objects.get(model=model).void_reason == VoidReason.REMOVED


def test_cancelled_game_is_not_a_missed_lock_and_not_picked_again() -> None:
    """Voiding is not a miss, and a cancelled game is never locked again."""
    model, game = _locked()
    Game.objects.filter(pk=game.pk).update(cancelled=True)
    with frozen_clock(KICKOFF + HOUR):
        summary = run_lock_sweep()
    assert summary.voided == 1
    assert summary.picks == 0
    assert not MissedLock.objects.exists()
    assert Pick.objects.filter(model=model, voided_at__isnull=True).count() == 0


def test_voided_pick_is_never_graded() -> None:
    """A voided pick on a finished game is left out of grading."""
    model, game = _locked()
    Game.objects.filter(pk=game.pk).update(
        completed=True, home_points=30, away_points=20
    )
    assert games_needing_grading(game.season_id, [game.week]) == [game.pk]
    Pick.objects.filter(model=model).update(
        voided_at=KICKOFF, void_reason=VoidReason.POSTPONED
    )
    assert games_needing_grading(game.season_id, [game.week]) == []


def test_postponed_game_is_voided_and_locked_again_before_the_new_kickoff() -> None:
    """A kickoff a day later voids the pick; the model locks the new kickoff."""
    model, game = _locked()
    new_kickoff = KICKOFF + timedelta(days=1)
    _move(game, new_kickoff)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2) as clock:
        summary = run_lock_sweep()
        assert summary.voided == 1
        assert Pick.objects.get(model=model).void_reason == VoidReason.POSTPONED
        assert not Pick.objects.filter(model=model, voided_at__isnull=True).exists()
        clock.move_to(new_kickoff - LEAD)
        relocked = run_lock_sweep()
    assert relocked.picks == 1
    live = Pick.objects.get(model=model, voided_at__isnull=True)
    assert live.locked_deadline == new_kickoff
    assert live.created_at > Pick.objects.get(voided_at__isnull=False).created_at
    assert Pick.objects.filter(model=model).count() == 2
    assert not MissedLock.objects.exists()
    # No lookahead: the second lock saw nothing from after its own moment,
    # and its snapshots are kept apart from the voided pick's.
    for snapshot in (live.home_snapshot, live.away_snapshot):
        assert snapshot.cutoff == new_kickoff - LEAD
        assert snapshot.lock_number == 2
    assert live.created_at <= new_kickoff


def test_postponed_game_not_locked_again_in_time_is_a_missed_lock() -> None:
    """If the sweep misses the new window, the miss is recorded as usual."""
    _, game = _locked()
    new_kickoff = KICKOFF + timedelta(days=1)
    _move(game, new_kickoff)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        run_lock_sweep()
    with frozen_clock(new_kickoff):
        run_lock_sweep()
    assert MissedLock.objects.get().game == game


def test_game_losing_its_date_is_voided() -> None:
    """A game with no date any more is postponed: its pick is voided."""
    model, game = _locked()
    _move(game, None)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        void_stale_picks()
    assert Pick.objects.get(model=model).void_reason == VoidReason.POSTPONED


def test_kickoff_moved_a_little_later_keeps_the_lock() -> None:
    """A move under POSTPONEMENT_HOURS keeps the existing pick, untouched."""
    model, game = _locked()
    before = Pick.objects.get(model=model)
    _move(game, KICKOFF + 23 * HOUR)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        summary = run_lock_sweep()
    assert summary.voided == 0
    after = Pick.objects.get(model=model)
    assert after.pk == before.pk
    assert after.voided_at is None


def test_postponement_threshold_is_exactly_the_setting() -> None:
    """A move of exactly 24 hours counts as postponed."""
    _, game = _locked()
    _move(game, KICKOFF + 24 * HOUR)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        assert void_stale_picks() == 1


def test_kickoff_moved_earlier_but_after_the_pick_keeps_it() -> None:
    """Moved earlier to a time still after the pick was made: the pick stands."""
    _, game = _locked()
    _move(game, KICKOFF - 10 * timedelta(minutes=1))
    with frozen_clock(KICKOFF - LEAD + timedelta(minutes=1)):
        assert void_stale_picks() == 0


def test_kickoff_moved_to_before_the_pick_was_made_voids_it() -> None:
    """A pick made after the new kickoff is voided and the miss recorded."""
    model, game = _locked()
    _move(game, KICKOFF - 2 * HOUR)
    with frozen_clock(KICKOFF - HOUR):
        summary = run_lock_sweep()
    assert summary.voided == 1
    assert Pick.objects.get(model=model).void_reason == VoidReason.LOCKED_LATE
    assert MissedLock.objects.get().game == game


def test_voiding_twice_changes_nothing() -> None:
    """A second pass leaves a voided pick as it was."""
    model, game = _locked()
    Game.objects.filter(pk=game.pk).update(cancelled=True)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        void_stale_picks()
        first = Pick.objects.get(model=model).voided_at
    with frozen_clock(KICKOFF):
        assert void_stale_picks() == 0
    assert Pick.objects.get(model=model).voided_at == first


def test_pick_without_a_recorded_deadline_is_only_voided_when_cancelled() -> None:
    """Older picks lack a locked deadline, so a move cannot be judged."""
    model, game = _locked()
    Pick.objects.filter(model=model).update(locked_deadline=None)
    _move(game, KICKOFF + 3 * 24 * HOUR)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        assert void_stale_picks() == 0
        Game.objects.filter(pk=game.pk).update(cancelled=True)
        assert void_stale_picks() == 1


def test_a_graded_pick_survives_a_later_move() -> None:
    """Once a game is graded, a later kickoff change cannot void its pick."""
    _, game = _locked()
    GradedScoreFactory.create(game=game)
    _move(game, KICKOFF + 5 * 24 * HOUR)
    with frozen_clock(KICKOFF + HOUR):
        assert void_stale_picks() == 0


def test_cancelled_after_grading_turns_the_grade_into_an_exclusion() -> None:
    """A graded game that is then cancelled voids the pick and clears its metrics."""
    model, game = _locked()
    pick = Pick.objects.get(model=model)
    Game.objects.filter(pk=game.pk).update(
        completed=True, home_points=30, away_points=20
    )
    game.refresh_from_db()
    grade_game(game, final_score_hash(game) or "")
    result = GradeResult.objects.get(pick=pick)
    assert result.su_correct is not None
    Game.objects.filter(pk=game.pk).update(
        cancelled=True, home_points=None, away_points=None
    )
    with frozen_clock(KICKOFF + HOUR):
        assert void_stale_picks() == 1
    result.refresh_from_db()
    assert result.exclusion_reason == ExclusionReason.PICK_VOIDED
    assert result.su_correct is None
    assert result.brier is None


def test_regrading_after_relock_grades_only_the_live_pick() -> None:
    """With a voided pick and a live one, grading writes one result, for the live pick."""
    model, game = _locked()
    new_kickoff = KICKOFF + timedelta(days=1)
    _move(game, new_kickoff)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2) as clock:
        run_lock_sweep()
        clock.move_to(new_kickoff - LEAD)
        run_lock_sweep()
    Game.objects.filter(pk=game.pk).update(
        completed=True, home_points=30, away_points=20
    )
    game.refresh_from_db()
    grade_game(game, final_score_hash(game) or "")
    result = GradeResult.objects.get(model=model, game=game)
    assert result.pick == Pick.objects.get(model=model, voided_at__isnull=True)
    assert result.exclusion_reason == ""


def test_kickoff_change_receiver_voids_a_postponed_pick() -> None:
    """The kickoff_changed signal voids at once, without waiting for a sweep."""
    model, game = _locked()
    _move(game, KICKOFF + 2 * 24 * HOUR)
    game.refresh_from_db()
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        requeue_lock_for_moved_game(sender=Game, game=game)
    assert Pick.objects.get(model=model).void_reason == VoidReason.POSTPONED


def test_grading_after_a_sync_voids_before_selecting_games() -> None:
    """A game played after a postponement never grades the old pick."""
    model, game = _locked()
    Game.objects.filter(pk=game.pk).update(
        start_date=KICKOFF + 3 * 24 * HOUR,
        completed=True,
        home_points=28,
        away_points=14,
    )
    run = SyncRunFactory.create(
        status=SyncRun.Status.SUCCEEDED,
        season=game.season_id,
        weeks_touched=[game.week],
    )
    with frozen_clock(KICKOFF + 4 * 24 * HOUR):
        enqueue_grading(sender=SyncRun, run=run)
    assert Pick.objects.get(model=model).void_reason == VoidReason.POSTPONED
    assert games_needing_grading(game.season_id, [game.week]) == []


def test_two_models_each_relock_their_own_game() -> None:
    """One model's live pick does not stop another model locking the same game."""
    fixture, first = world()
    game = upcoming(fixture)
    from predictions.tests.factories import PredictiveModelFactory

    second = PredictiveModelFactory.create(
        config_snapshot=first.config_snapshot, config_hash=first.config_hash
    )
    PredictiveModel.objects.filter(pk=second.pk).update(created_at=first.created_at)
    with frozen_clock(KICKOFF - LEAD):
        run_lock_sweep()
    assert Pick.objects.filter(game=game, voided_at__isnull=True).count() == 2
