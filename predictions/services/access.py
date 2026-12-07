"""Who may change a predictive model: its owner only.

The same rule as editing the ranking it came from (Josh, 2026-12-07).
"""

from django.core.exceptions import PermissionDenied

from predictions.models import PredictiveModel
from rankings.services.access import Actor


def can_edit_model(user: Actor, model: PredictiveModel) -> bool:
    """Return whether ``user`` is the signed-in, active owner of ``model``."""
    return bool(
        user is not None
        and user.is_authenticated
        and user.is_active
        and model.owner_id == getattr(user, "pk", None)
    )


def can_view_model(user: Actor, model: PredictiveModel) -> bool:
    """Return whether ``user`` may open ``model`` by its link.

    Any active signed-in member may, as for rankings: ``link_only`` only keeps a
    model out of lists. Anonymous visitors see nothing.
    """
    return bool(user is not None and user.is_authenticated and user.is_active)


def require_model_view(user: Actor, model: PredictiveModel) -> None:
    """Raise ``PermissionDenied`` unless ``user`` may open ``model``."""
    if not can_view_model(user, model):
        raise PermissionDenied


def require_model_edit(user: Actor, model: PredictiveModel) -> None:
    """Raise ``PermissionDenied`` unless ``user`` owns ``model``."""
    if not can_edit_model(user, model):
        raise PermissionDenied
