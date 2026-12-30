"""Write to, and read from, the append-only model audit log (E8-09)."""

import logging
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from django.db.models import F, Q

from accounts.models import User
from predictions.models import AuditEventKind, ModelAuditEvent, Pick, PredictiveModel
from stats.models import Game

logger = logging.getLogger(__name__)


def record_event(
    model: PredictiveModel | int,
    kind: AuditEventKind,
    *,
    actor: User | None = None,
    game: Game | None = None,
    pick: Pick | None = None,
    related_model: PredictiveModel | None = None,
    occurred_at: datetime | None = None,
    detail: dict[str, Any] | None = None,
) -> ModelAuditEvent:
    """Append one event to ``model``'s log and return it.

    ``model`` may be the instance or its id. Call it inside the transaction
    that makes the change, so the event and the change commit together.
    """
    fields: dict[str, Any] = {
        "kind": kind,
        "game": game,
        "pick": pick,
        "related_model": related_model,
        "actor_user_id": actor.pk if actor is not None else None,
        "detail": detail or {},
    }
    if occurred_at is not None:
        fields["occurred_at"] = occurred_at
    if isinstance(model, int):
        fields["model_id"] = model
    else:
        fields["model"] = model
    event = ModelAuditEvent.objects.create(**fields)
    logger.info("Audit event %s for model %s: %s", event.pk, event.model_id, kind)
    return event


def record_events(
    model_ids: Iterable[int],
    kind: AuditEventKind,
    *,
    game: Game,
    detail: dict[str, Any],
) -> None:
    """Append the same event to each model's log with one insert.

    As with :func:`record_event`, call it inside the transaction that makes the
    change.
    """
    events = ModelAuditEvent.objects.bulk_create(
        [
            ModelAuditEvent(model_id=model_id, kind=kind, game=game, detail=detail)
            for model_id in model_ids
        ]
    )
    for event in events:
        logger.info("Audit event %s for model %s: %s", event.pk, event.model_id, kind)


def all_picks_locked_before_kickoff(model: PredictiveModel) -> bool:
    """Return whether the log and the picks both show every live pick was early.

    True only when the model has a ``locked`` event, at least one live pick,
    and no live pick whose game has no kickoff time or whose pick was made at
    or after that kickoff. Voided picks do not count: each was voided on the
    record (``pick_voided``), and its replacement is judged on its own.
    """
    if not ModelAuditEvent.objects.filter(
        model=model, kind=AuditEventKind.LOCKED
    ).exists():
        return False
    live = Pick.objects.filter(model=model, voided_at__isnull=True)
    if not live.exists():
        return False
    late = live.filter(
        Q(game__start_date__isnull=True) | Q(created_at__gte=F("game__start_date"))
    )
    return not late.exists()
