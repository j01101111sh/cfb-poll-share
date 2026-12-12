"""Tell model owners when games their model picked have been graded."""

import logging
from collections.abc import Iterable

from django.db.models import Count
from django.urls import reverse

from accounts.models import NotificationKind
from accounts.services.notifications import notify
from predictions.models import Pick, PickStatus, PredictiveModel

logger = logging.getLogger(__name__)


def notify_graded(game_ids: Iterable[int]) -> int:
    """Notify each model's owner how many of its picks were just graded.

    One notification per model per call, so a busy Saturday is a few messages,
    not one per game. Returns how many notifications were sent.
    """
    ids = list(game_ids)
    if not ids:
        return 0
    counts = dict(
        Pick.objects.filter(
            game_id__in=ids, status=PickStatus.PICK, voided_at__isnull=True
        )
        .values_list("model_id")
        .annotate(total=Count("pk"))
    )
    sent = 0
    for model in PredictiveModel.objects.filter(pk__in=counts).select_related("owner"):
        if model.owner is None:
            continue
        total = counts[model.pk]
        notification = notify(
            model.owner,
            NotificationKind.MODEL_GRADED,
            title=f"{model.name}: {total} pick{'s' * (total != 1)} graded",
            body="Final scores are in. See how it did on its game log.",
            link=reverse("predictions:game-log", args=[model.slug]),
        )
        sent += notification is not None
    return sent
