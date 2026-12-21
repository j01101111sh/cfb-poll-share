"""Pick the games to grade after a sync, and grade each under a lock (E9-01).

Grading is driven by data arriving: a successful sync finds games that became
final, or whose final score changed since they were last graded (compared by
score hash), and enqueues one grading task for them. A failed sync never
announces completion, so it enqueues nothing.
"""

import logging
from collections.abc import Iterable

from django.db import connection, transaction
from django.db.models import Exists, OuterRef, Q

from predictions.models import MissedLock, Pick, PickStatus
from predictions.services.grading import grade_game
from predictions.services.score_hash import final_score_hash
from stats.models import Game

logger = logging.getLogger(__name__)

# Namespace for per-game advisory locks, distinct from the sync and startup locks.
_GRADE_LOCK_NAMESPACE = int.from_bytes(b"gr", "big")


def games_needing_grading(season: int, weeks: Iterable[int]) -> list[int]:
    """Return ids of final games in ``weeks`` of ``season`` not graded at their score.

    A game counts if a model picked it, made no pick, or missed its lock. A game
    nobody has anything recorded for has nothing to grade.
    """
    week_list = sorted(set(weeks))
    if not week_list:
        return []
    # A pick whose model missed its lock window for the game is excluded from
    # grading (E8-05); such a pick should not exist, so this is a backstop.
    missed = MissedLock.objects.filter(model=OuterRef("model"), game=OuterRef("game"))
    picked = (
        Pick.objects.filter(status=PickStatus.PICK, voided_at__isnull=True)
        .exclude(Exists(missed))
        .values("game_id")
    )
    # A game with only a no_pick, or only a missed lock, is graded too so the
    # exclusion is recorded with its reason (E9-02).
    unpicked = Pick.objects.filter(
        status=PickStatus.NO_PICK, voided_at__isnull=True
    ).values("game_id")
    lock_only = MissedLock.objects.exclude(
        Exists(Pick.objects.filter(model=OuterRef("model"), game=OuterRef("game")))
    ).values("game_id")
    games = Game.objects.filter(
        Q(pk__in=picked) | Q(pk__in=unpicked) | Q(pk__in=lock_only),
        season__year=season,
        week__in=week_list,
        completed=True,
    ).select_related("graded_score")
    needed: list[int] = []
    for game in games:
        current = final_score_hash(game)
        if current is None:
            continue
        graded = getattr(game, "graded_score", None)
        if graded is None or graded.score_hash != current:
            needed.append(game.pk)
    return sorted(needed)


def _try_game_lock(game_id: int) -> bool:
    """Take a transaction-scoped advisory lock on ``game_id`` without waiting."""
    key = (_GRADE_LOCK_NAMESPACE << 32) | game_id
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [key])
        row = cursor.fetchone()
    return bool(row and row[0])


def grade_games(game_ids: Iterable[int]) -> int:
    """Grade each game that still needs it; return how many were graded.

    See :func:`grade_game_ids` for which ones.
    """
    return len(grade_game_ids(game_ids))


def grade_game_ids(game_ids: Iterable[int], *, refresh: bool = True) -> list[int]:
    """Grade each game that still needs it; return the ids that were graded.

    Each game is graded in its own transaction under an advisory lock, so two
    tasks never grade the same game at once: the second skips it. The hash is
    rechecked under the lock, so a game the first task already graded is not
    graded again. With ``refresh`` off the result summaries are left for the
    caller to rebuild (see :func:`grade_game`).
    """
    graded: list[int] = []
    for game_id in game_ids:
        with transaction.atomic():
            if not _try_game_lock(game_id):
                logger.info("Game %s is being graded elsewhere; skipped", game_id)
                continue
            game = (
                Game.objects.filter(pk=game_id).select_related("graded_score").first()
            )
            if game is None:
                continue
            current = final_score_hash(game)
            if current is None:
                continue
            existing = getattr(game, "graded_score", None)
            if existing is not None and existing.score_hash == current:
                continue
            grade_game(game, current, refresh=refresh)
            graded.append(game_id)
    return graded
