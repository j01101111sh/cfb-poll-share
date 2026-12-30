"""The lock sweep: lock picks for games about to kick off, and record misses.

The sweep is what makes locking independent of any single worker or per-game
task. Each run, for every active model, it:

1. makes picks for games whose lock window is open (``generate_picks`` with
   ``before = now + lead``), and
2. records a ``MissedLock`` for every tracked game whose window closed with no
   pick, so the game is excluded from that model's grading.

Everything here reads only the database. It is safe to run any number of times
and from several workers at once: the (model, game) unique constraint and the
row lock taken inside each pick's transaction make a second run a no-op.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import NotificationKind
from accounts.services.notifications import notify
from predictions.models import (
    AuditEventKind,
    LockSweepRun,
    MissedLock,
    Pick,
    PredictiveModel,
)
from predictions.services.audit import record_event
from predictions.services.lock_inputs import LockInputs
from predictions.services.lock_window import lock_deadline, lock_lead
from predictions.services.picks import generate_picks
from predictions.services.schedule_changes import void_stale_picks
from predictions.services.tracking import tracks_game
from stats.models import Game

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SweepSummary:
    """What one sweep did, summed over models."""

    models: int
    picks: int
    no_picks: int
    missed: int
    failed_models: int
    voided: int = 0


def record_missed_locks(model: PredictiveModel, now: datetime) -> int:
    """Record a missed lock for each tracked game whose window closed unpicked.

    Cancelled games and games missing from the feed are left alone: nothing was
    expected of them. Returns the number of records made.
    """
    # A deadline is at most a day before the kickoff (a game with no time), so
    # a game kicking off within a day of ``now`` may already be past its deadline.
    candidates = (
        Game.objects.filter(
            start_date__gt=model.created_at,
            start_date__lte=now + timedelta(days=1),
            cancelled=False,
            missing_from_feed=False,
        )
        .exclude(
            pk__in=Pick.objects.filter(model=model, voided_at__isnull=True).values(
                "game_id"
            )
        )
        .exclude(pk__in=MissedLock.objects.filter(model=model).values("game_id"))
        .order_by("start_date", "cfbd_id")
    )
    made = 0
    for game in candidates:
        deadline = lock_deadline(game)
        if deadline is None or game.start_date is None or deadline > now:
            continue
        if not tracks_game(model, game.start_date):
            continue
        with transaction.atomic():
            # The same row lock a pick takes, so a pick still being written
            # either commits first (and is seen here) or never starts.
            fresh = Game.objects.select_for_update().get(pk=game.pk)
            if Pick.objects.filter(
                model=model, game=fresh, voided_at__isnull=True
            ).exists():
                continue
            fresh_deadline = lock_deadline(fresh)
            if fresh_deadline is None or fresh_deadline > now:
                # A sync moved the kickoff later while we were looking.
                continue
            _, created = MissedLock.objects.get_or_create(
                model=model, game=fresh, defaults={"deadline": fresh_deadline}
            )
            if created:
                record_event(
                    model,
                    AuditEventKind.MISSED_LOCK,
                    game=fresh,
                    detail={"deadline": fresh_deadline.isoformat()},
                )
        if created:
            made += 1
            logger.warning(
                "Model %s missed the lock for game %s (deadline %s)",
                model.pk,
                fresh.pk,
                fresh_deadline.isoformat(),
            )
    return made


def _notify_missed_locks(model: PredictiveModel, count: int) -> None:
    """Tell the model's owner that ``count`` games locked without a pick."""
    if model.owner is None:
        return
    notify(
        model.owner,
        NotificationKind.MISSED_LOCK,
        title=f"{model.name} missed {count} lock{'s' * (count != 1)}",
        body="These games had no pick when their lock window closed, so they are "
        "left out of its grading.",
        link=reverse("predictions:model", args=[model.slug]) + "?tab=activity",
    )


def run_lock_sweep(
    now: datetime | None = None,
    *,
    clock: Callable[[], datetime] = timezone.now,
) -> SweepSummary:
    """Lock picks for every active model, then record the locks that were missed.

    ``now`` is the sweep's moment (the data cutoff of its picks); ``clock`` is
    the real clock that each pick's transaction rechecks against. A failure for
    one model is logged and does not stop the others.
    """
    moment = now if now is not None else clock()
    started_at = clock()
    before = moment + lock_lead()
    picks = no_picks = missed = failed = 0
    # Void first, so a postponed game can be locked again in this same sweep.
    voided = void_stale_picks(clock())
    models = list(PredictiveModel.objects.filter(retired_at__isnull=True))
    # Polls, ratings, lines and scores are read once for all models and games.
    inputs = LockInputs()
    for model in models:
        try:
            summary = generate_picks(
                model, now=moment, before=before, clock=clock, inputs=inputs
            )
            picks += summary.picks
            no_picks += summary.no_picks
            # Judged at the real time, after any picks, never earlier.
            made = record_missed_locks(model, clock())
            missed += made
            if made:
                _notify_missed_locks(model, made)
        except Exception:
            failed += 1
            logger.exception("Lock sweep failed for model %s", model.pk)
    logger.info(
        "Lock sweep: %d models, %d picks, %d no_picks, %d missed, %d voided, %d failed",
        len(models),
        picks,
        no_picks,
        missed,
        voided,
        failed,
    )
    finished_at = clock()
    LockSweepRun.objects.create(
        started_at=started_at,
        finished_at=finished_at,
        models_swept=len(models),
        picks=picks,
        no_picks=no_picks,
        missed=missed,
        failed_models=failed,
    )
    LockSweepRun.objects.filter(
        finished_at__lt=finished_at - timedelta(days=LockSweepRun.RETENTION_DAYS)
    ).delete()
    return SweepSummary(
        models=len(models),
        picks=picks,
        no_picks=no_picks,
        missed=missed,
        failed_models=failed,
        voided=voided,
    )
