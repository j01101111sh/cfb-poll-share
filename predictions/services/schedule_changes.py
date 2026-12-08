"""Void picks that a schedule change made unfair or meaningless (E8-06).

A pick is only honest if the game it was made for is the game that gets played,
and it was made before that game kicked off. Syncs change the schedule after a
pick is locked, so each sweep (and each kickoff move or finished sync) checks
live picks against the game as it stands now:

- a **cancelled** game, or one dropped from the feed, voids its picks;
- a game **postponed** (its kickoff moved later by ``POSTPONEMENT_HOURS`` or
  more, or its date taken away) voids its picks, and the model locks again if
  the new kickoff gives it a window;
- a kickoff moved **later by less** than that keeps the pick and its lock;
- a kickoff moved **earlier**, to a time at or before the pick was made, voids
  the pick (it would otherwise have been made after kickoff). That window has
  closed, so the sweep records a missed lock.

A void sets ``voided_at`` and ``void_reason`` on the pick once and never
changes it; the pick's numbers stay for the record. Voided picks are never
graded. Everything here reads only the database.
"""

import logging
from collections.abc import Iterable
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from core.services import runtime_settings
from predictions.models import AuditEventKind, GradedScore, Pick, VoidReason
from predictions.services.audit import record_event
from predictions.services.grading import mark_result_voided
from predictions.services.lock_window import lock_deadline
from stats.models import Game

logger = logging.getLogger(__name__)


def postponement_threshold() -> timedelta:
    """Return how far later a kickoff must move to count as a postponement."""
    return timedelta(hours=runtime_settings.get_int("POSTPONEMENT_HOURS"))


def void_reason_for(pick: Pick, game: Game) -> VoidReason | None:
    """Return why ``pick`` is void given ``game`` as it stands, or None if it stands.

    ``game`` must be current. A pick with no recorded ``locked_deadline`` (made
    before this was tracked) is only voided for cancellation or removal.
    """
    if game.cancelled:
        return VoidReason.CANCELLED
    if game.missing_from_feed and not game.completed:
        return VoidReason.REMOVED
    if pick.locked_deadline is None:
        return None
    deadline = lock_deadline(game)
    if deadline is None:
        # The game lost its date: what the pick saw was for a game that is
        # no longer scheduled.
        return VoidReason.POSTPONED
    if deadline < pick.locked_deadline and deadline <= pick.created_at:
        return VoidReason.LOCKED_LATE
    if deadline - pick.locked_deadline >= postponement_threshold():
        return VoidReason.POSTPONED
    return None


def _may_void(game: Game, reason: VoidReason) -> bool:
    """Return whether ``reason`` may void picks on ``game``, graded or not."""
    graded = GradedScore.objects.filter(game=game).exists()
    return not graded or reason in (VoidReason.CANCELLED, VoidReason.REMOVED)


def _void_one(pick_id: int, now: datetime) -> VoidReason | None:
    """Void one pick if, with its game row locked, it still should be."""
    with transaction.atomic():
        # The row lock a pick takes, so a void and a re-lock never interleave.
        pick = (
            Pick.objects.select_related("game", "model")
            .select_for_update(of=("self",))
            .filter(pk=pick_id, voided_at__isnull=True)
            .first()
        )
        if pick is None:
            return None
        game = Game.objects.select_for_update().get(pk=pick.game_id)
        reason = void_reason_for(pick, game)
        if reason is None or not _may_void(game, reason):
            return None
        Pick.objects.filter(pk=pick.pk).update(voided_at=now, void_reason=reason)
        mark_result_voided(pick)
        record_event(
            pick.model,
            AuditEventKind.PICK_VOIDED,
            game=game,
            pick=pick,
            occurred_at=now,
            detail={"reason": reason.value},
        )
    logger.warning(
        "Voided pick %s (model %s, game %s): %s; kickoff when locked %s, now %s",
        pick.pk,
        pick.model_id,
        pick.game_id,
        reason.value,
        pick.locked_deadline.isoformat() if pick.locked_deadline else "unknown",
        game.start_date.isoformat() if game.start_date else "none",
    )
    return reason


def void_stale_picks(
    now: datetime | None = None, *, game_ids: Iterable[int] | None = None
) -> int:
    """Void every live pick that a schedule change invalidated; return how many.

    ``game_ids`` narrows the check to those games. A game already graded was
    played, so a later move cannot invalidate its picks; only cancellation or
    removal can, and then the pick's grade is turned into an exclusion.
    """
    moment = now if now is not None else timezone.now()
    live = Pick.objects.filter(voided_at__isnull=True).select_related("game")
    if game_ids is not None:
        live = live.filter(game_id__in=list(game_ids))
    voided = 0
    for pick in live:
        # Cheap pre-check on the loaded row; the real decision is made under lock.
        reason = void_reason_for(pick, pick.game)
        if reason is None or not _may_void(pick.game, reason):
            continue
        if _void_one(pick.pk, moment) is not None:
            voided += 1
    return voided
