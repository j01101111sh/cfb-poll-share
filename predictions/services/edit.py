"""Edit an unlocked predictive model; locked ones accept presentation edits only."""

import logging
from typing import Any

from django.db import transaction

from accounts.models import User
from predictions.exceptions import ModelLockedError
from predictions.models import PredictiveModel
from predictions.services.access import require_model_edit
from predictions.services.classify import hash_snapshot

logger = logging.getLogger(__name__)


def update_model(
    user: User,
    model: PredictiveModel,
    *,
    name: str | None = None,
    description: str | None = None,
    visibility: str | None = None,
    hfa_points: float | None = None,
    k: float | None = None,
    sigma: float | None = None,
    config_snapshot: dict[str, Any] | None = None,
) -> PredictiveModel:
    """Apply the given changes to ``model``; ``None`` leaves a field as it is.

    Name, description and visibility can always change. The recipe, home-field
    advantage, ``k`` and ``sigma`` can change only until the model locks; after
    that they raise ``ModelLockedError`` and the caller should fork instead.
    Only the owner may edit.

    Raises:
        PermissionDenied: If ``user`` does not own ``model``.
        ModelLockedError: If a frozen field is given on a locked model.
        ValidationError: If a value is out of range.
    """
    require_model_edit(user, model)
    frozen = {
        "hfa_points": hfa_points,
        "k": k,
        "sigma": sigma,
        "config_snapshot": config_snapshot,
    }
    requested = [field for field, value in frozen.items() if value is not None]
    with transaction.atomic():
        # Lock the row so a concurrent first pick cannot slip between the check and save.
        current = PredictiveModel.objects.select_for_update().get(pk=model.pk)
        if current.is_locked and requested:
            raise ModelLockedError(requested)
        for field, value in {
            "name": name.strip()[:120] if name is not None else None,
            "description": description,
            "visibility": visibility,
            **frozen,
        }.items():
            if value is not None:
                setattr(current, field, value)
        if config_snapshot is not None:
            current.config_hash = hash_snapshot(config_snapshot)
        current.full_clean(exclude=["owner", "source_ranking", "parent"])
        current.save()
    model.refresh_from_db()
    logger.info("Predictive model %s edited by user %s", model.pk, user.pk)
    return model
