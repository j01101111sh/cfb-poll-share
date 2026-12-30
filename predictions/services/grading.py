"""Grade every pick on a finished game, idempotently (E9-02).

``grade_game`` writes one :class:`GradeResult` per model and game, bulk upserting
by that pair, so grading the same score twice leaves identical rows. When the
final score differs from the one last graded, the game is re-graded in place
and a :class:`GradeAuditEvent` records the correction. The season and weekly
summaries are refreshed after each game (E9-05), so a re-grade replaces the old
numbers.

No lookahead (ADR 0005): the Vegas favorite and poll ranks come from the values
copied onto the pick when it locked, never from a later line or poll.
"""

import logging
from typing import Any

from django.utils import timezone

from predictions.models import (
    AuditEventKind,
    ExclusionReason,
    GradeAuditEvent,
    GradedScore,
    GradeResult,
    MissedLock,
    Pick,
    PickStatus,
)
from predictions.services.audit import record_events
from predictions.services.metrics import (
    CLOSE_GAME_SPREAD,
    GradedPick,
    brier_score,
    log_loss,
)
from predictions.services.result_summaries import refresh_game
from stats.models import Game

logger = logging.getLogger(__name__)


def rank_favorite(home_rank: int | None, away_rank: int | None) -> bool | None:
    """Return True if the better-ranked side is home, False if away, else None.

    Ranked beats unranked. Two unranked teams, or equal ranks, make no call.
    """
    if home_rank is None and away_rank is None:
        return None
    if away_rank is None:
        return True
    if home_rank is None:
        return False
    if home_rank == away_rank:
        return None
    return home_rank < away_rank


def _excluded(reason: ExclusionReason, score_hash: str, game: Game) -> dict[str, Any]:
    """Return the field values of an excluded result: the score, no metrics."""
    return {
        "exclusion_reason": reason.value,
        "score_hash": score_hash,
        "home_points": game.home_points,
        "away_points": game.away_points,
    }


def _graded_fields(pick: Pick, game: Game, score_hash: str) -> dict[str, Any]:
    """Return the field values for a pick on a game with a winner."""
    home_points = game.home_points
    away_points = game.away_points
    if home_points is None or away_points is None:  # guarded by the score hash
        raise ValueError("game has no final score")
    margin = home_points - away_points
    spread = float(pick.line_spread) if pick.line_spread is not None else None
    graded = GradedPick(
        pick_home=bool(pick.pick_home),
        actual_home_margin=float(margin),
        home_win_probability=pick.home_win_probability,
        predicted_margin=pick.margin,
        spread=spread,
    )
    home_won = margin > 0
    # An empty line_favorite means no line, or a pick'em with no favorite.
    vegas_home = {"home": True, "away": False}.get(pick.line_favorite)
    ap_home = (
        rank_favorite(pick.home_ap_rank, pick.away_ap_rank)
        if pick.ap_poll_id is not None
        else None
    )
    cfp_home = (
        rank_favorite(pick.home_cfp_rank, pick.away_cfp_rank)
        if pick.cfp_poll_id is not None
        else None
    )
    return {
        "exclusion_reason": "",
        "score_hash": score_hash,
        "home_points": home_points,
        "away_points": away_points,
        "actual_margin": margin,
        "su_correct": graded.correct,
        "abs_margin_error": abs((pick.margin or 0.0) - margin),
        "brier": brier_score([graded]).value,
        "log_loss": log_loss([graded]).value,
        "close_game": None if spread is None else abs(spread) <= CLOSE_GAME_SPREAD,
        "vegas_favorite_home": vegas_home,
        "vegas_favorite_won": None if vegas_home is None else vegas_home == home_won,
        "agreed_with_vegas": (
            None if vegas_home is None else vegas_home == graded.pick_home
        ),
        "ap_pick_home": ap_home,
        "ap_pick_won": None if ap_home is None else ap_home == home_won,
        "cfp_pick_home": cfp_home,
        "cfp_pick_won": None if cfp_home is None else cfp_home == home_won,
        "baseline_won": {
            key: call == home_won for key, call in pick.baseline_calls.items()
        },
    }


def _result_fields(
    pick: Pick, game: Game, score_hash: str, *, missed_lock: bool
) -> dict[str, Any]:
    """Return a pick's result fields, or its exclusion if it cannot be graded."""
    if pick.status == PickStatus.NO_PICK:
        return _excluded(ExclusionReason.NO_PICK, score_hash, game)
    if missed_lock:
        return _excluded(ExclusionReason.MISSED_LOCK, score_hash, game)
    if pick.voided_at is not None:  # a schedule change voided it (E8-06)
        return _excluded(ExclusionReason.PICK_VOIDED, score_hash, game)
    if game.home_points == game.away_points:  # a tie has no winner to grade
        return _excluded(ExclusionReason.VOIDED, score_hash, game)
    return _graded_fields(pick, game, score_hash)


# Every field an upsert may overwrite, so a re-grade clears stale metrics.
_RESET: dict[str, Any] = {
    "actual_margin": None,
    "su_correct": None,
    "abs_margin_error": None,
    "brier": None,
    "log_loss": None,
    "close_game": None,
    "vegas_favorite_home": None,
    "vegas_favorite_won": None,
    "agreed_with_vegas": None,
    "ap_pick_home": None,
    "ap_pick_won": None,
    "cfp_pick_home": None,
    "cfp_pick_won": None,
    "baseline_won": {},
}

# What a conflicting row has overwritten: everything but its model and game.
_UPSERT_FIELDS: list[str] = [
    "pick",
    "exclusion_reason",
    "score_hash",
    "home_points",
    "away_points",
    *_RESET,
]


def grade_picks(game: Game, score_hash: str) -> int:
    """Upsert a result for each pick and missed lock on ``game``; return the count."""
    missed = set(
        MissedLock.objects.filter(game=game).values_list("model_id", flat=True)
    )
    # A re-locked game has a voided pick and a live one per model; the newest
    # pick is the one that counts, so the older ones get no result of their own.
    results: dict[int, GradeResult] = {}
    for pick in Pick.objects.filter(game=game).order_by(
        "model_id", "-created_at", "-pk"
    ):
        if pick.model_id in results:
            continue
        fields = _RESET | _result_fields(
            pick, game, score_hash, missed_lock=pick.model_id in missed
        )
        results[pick.model_id] = GradeResult(
            model_id=pick.model_id, game=game, pick=pick, **fields
        )
    for model_id in sorted(missed - results.keys()):
        fields = _RESET | _excluded(ExclusionReason.MISSED_LOCK, score_hash, game)
        results[model_id] = GradeResult(
            model_id=model_id, game=game, pick=None, **fields
        )
    GradeResult.objects.bulk_create(
        list(results.values()),
        update_conflicts=True,
        unique_fields=["model", "game"],
        update_fields=_UPSERT_FIELDS,
    )
    return len(results)


def mark_result_voided(pick: Pick) -> None:
    """Turn a pick's existing grade into an exclusion after the pick is voided.

    A game cancelled after it was graded has no score to regrade at, so the
    result is rewritten here: metrics cleared, reason ``pick_voided``.
    """
    GradeResult.objects.filter(pick=pick).update(
        **_RESET, exclusion_reason=ExclusionReason.PICK_VOIDED.value
    )
    refresh_game(pick.game)


def grade_game(game: Game, score_hash: str, *, refresh: bool = True) -> None:
    """Grade ``game`` at ``score_hash`` and record that this score was graded.

    Safe to call again: results are upserted by model and game. If the game was
    graded at a different score, the change is written as an audit event.
    With ``refresh`` off the caller must rebuild the summaries itself, as the
    demo seed does once after grading many games.
    """
    previous = GradedScore.objects.filter(game=game).first()
    old = (
        GradeResult.objects.filter(game=game)
        .values_list("home_points", "away_points")
        .first()
    )
    count = grade_picks(game, score_hash)
    if refresh:
        refresh_game(game)
    now = timezone.now()
    GradedScore.objects.bulk_create(
        [GradedScore(game=game, score_hash=score_hash, graded_at=now)],
        update_conflicts=True,
        unique_fields=["game"],
        update_fields=["score_hash", "graded_at"],
    )
    if previous is not None and previous.score_hash != score_hash:
        GradeAuditEvent.objects.create(
            game=game,
            previous_score_hash=previous.score_hash,
            new_score_hash=score_hash,
            previous_home_points=old[0] if old else None,
            previous_away_points=old[1] if old else None,
            new_home_points=game.home_points or 0,
            new_away_points=game.away_points or 0,
            results_regraded=count,
        )
        regraded = (
            GradeResult.objects.filter(game=game)
            .values_list("model_id", flat=True)
            .distinct()
        )
        record_events(
            regraded,
            AuditEventKind.REGRADED,
            game=game,
            detail={
                "previous_score_hash": previous.score_hash,
                "new_score_hash": score_hash,
            },
        )
        logger.info(
            "Game %s re-graded after a score change; %s results updated",
            game.pk,
            count,
        )
