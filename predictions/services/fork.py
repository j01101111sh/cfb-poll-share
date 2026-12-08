"""Fork a locked predictive model into its next version."""

import logging
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max

from accounts.models import User
from predictions.models import AuditEventKind, PredictiveModel
from predictions.services.access import require_model_edit
from predictions.services.audit import record_event
from predictions.services.classify import hash_snapshot

logger = logging.getLogger(__name__)

# Tries at taking the next version number when forks race.
VERSION_ATTEMPTS = 5


def fork_model(
    user: User,
    parent: PredictiveModel,
    *,
    name: str | None = None,
    description: str | None = None,
    hfa_points: float | None = None,
    k: float | None = None,
    sigma: float | None = None,
    config_snapshot: dict[str, Any] | None = None,
) -> PredictiveModel:
    """Create version ``n + 1`` of ``parent`` with the given changes.

    The fork keeps ``parent`` as its ``parent`` and shares its ``base_slug``.
    It starts unlocked and tracks games that kick off after this moment (its
    own ``created_at``); the old version stays as it was and keeps tracking its
    own games. ``None`` keeps the parent's value, except that a new
    ``config_snapshot`` clears ``k`` and ``sigma`` unless given, because the
    parent's fit no longer applies.

    Raises:
        PermissionDenied: If ``user`` does not own ``parent``.
        ValidationError: If ``parent`` is not locked yet (edit it instead) or a
            value is out of range.
    """
    require_model_edit(user, parent)
    if not parent.is_locked:
        raise ValidationError("This model is not locked yet. Edit it instead.")
    recipe = config_snapshot if config_snapshot is not None else parent.config_snapshot
    refit = config_snapshot is not None
    for _ in range(VERSION_ATTEMPTS):
        top = PredictiveModel.objects.filter(base_slug=parent.base_slug).aggregate(
            top=Max("version")
        )["top"]
        version = int(top) + 1
        fork = PredictiveModel(
            owner=user,
            name=name.strip()[:120]
            if name is not None and name.strip()
            else parent.name,
            description=parent.description if description is None else description,
            base_slug=parent.base_slug,
            version=version,
            slug=f"{parent.base_slug}-v{version}",
            source_ranking=parent.source_ranking,
            config_snapshot=recipe,
            config_hash=hash_snapshot(recipe),
            hfa_points=parent.hfa_points if hfa_points is None else hfa_points,
            k=k if k is not None else (None if refit else parent.k),
            sigma=sigma if sigma is not None else (None if refit else parent.sigma),
            visibility=parent.visibility,
            parent=parent,
        )
        fork.full_clean(exclude=["slug", "owner", "source_ranking", "parent"])
        try:
            with transaction.atomic():
                fork.save()
                record_event(
                    fork,
                    AuditEventKind.FORKED,
                    actor=user,
                    related_model=parent,
                    detail={"version": version, "parent_version": parent.version},
                )
        except IntegrityError:
            # Another fork took this version number first; try the next one.
            continue
        logger.info("Predictive model %s forked to %s", parent.pk, fork.pk)
        return fork
    raise RuntimeError("Could not take a free version number")  # pragma: no cover
