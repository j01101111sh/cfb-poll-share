"""Weekend recaps for webhook endpoints: what locked on Saturday, what graded on Sunday.

Recaps go to staff-configured chat or push services, which may be public, so
they name only models that are visible to everyone on the instance.
"""

import logging
from datetime import datetime, timedelta

from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from accounts.models import WebhookEvent
from accounts.services.webhooks import dispatch
from predictions.models import GradeResult, MissedLock, Pick, PickStatus
from rankings.models import Visibility

logger = logging.getLogger(__name__)

LOCK_LOOKBACK = timedelta(hours=24)
GRADING_LOOKBACK = timedelta(hours=72)
# A model needs this many graded games to be named best of the weekend.
MIN_GAMES_TO_NAME = 5


def lock_recap(now: datetime | None = None) -> int:
    """Send the lock recap for the last day; return how many endpoints got it.

    Nothing is sent when nothing locked and nothing was missed.
    """
    moment = now or timezone.now()
    since = moment - LOCK_LOOKBACK
    picks = Pick.objects.filter(
        status=PickStatus.PICK, voided_at__isnull=True, created_at__gte=since
    )
    totals = picks.aggregate(
        picks=Count("pk"),
        games=Count("game_id", distinct=True),
        models=Count("model_id", distinct=True),
    )
    missed = MissedLock.objects.filter(detected_at__gte=since).count()
    if not totals["picks"] and not missed:
        return 0
    body = (
        f"{totals['picks']} picks locked across {totals['games']} games "
        f"from {totals['models']} models."
    )
    if missed:
        body += f" {missed} lock{'s' * (missed != 1)} missed."
    return dispatch(
        WebhookEvent.LOCK_RECAP,
        title="Saturday lock recap",
        body=body,
        link=reverse("predictions:index"),
        dedupe_key=f"lock-recap-{moment.date().isoformat()}",
    )


def grading_recap(now: datetime | None = None) -> int:
    """Send the grading recap for games of the last three days.

    Returns how many endpoints got it; nothing is sent when no game was graded.
    """
    moment = now or timezone.now()
    results = GradeResult.objects.filter(
        exclusion_reason="", game__start_date__gte=moment - GRADING_LOOKBACK
    )
    totals = results.aggregate(
        graded=Count("pk"), correct=Count("pk", filter=Q(su_correct=True))
    )
    if not totals["graded"]:
        return 0
    body = (
        f"{totals['correct']} of {totals['graded']} picks were right "
        f"({totals['correct'] / totals['graded']:.0%})."
    )
    best = (
        results.filter(
            model__visibility=Visibility.INSTANCE_PUBLIC, model__retired_at__isnull=True
        )
        .values("model__name")
        .annotate(graded=Count("pk"), correct=Count("pk", filter=Q(su_correct=True)))
        .filter(graded__gte=MIN_GAMES_TO_NAME)
        .order_by("-correct", "graded", "model__name")
        .first()
    )
    if best is not None:
        body += (
            f" Best: {best['model__name']}, {best['correct']} of {best['graded']}."
        )
    return dispatch(
        WebhookEvent.GRADING_RECAP,
        title="Sunday grading recap",
        body=body,
        link=reverse("predictions:index"),
        dedupe_key=f"grading-recap-{moment.date().isoformat()}",
    )
