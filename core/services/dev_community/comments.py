"""Demo comments on the locked models, with a reply and a reported comment.

Comments are written directly because ``post_comment`` counts every post against
a per-member limit kept in the cache. The report goes through
``report_comment``, so the owner's notification is the real one.
"""

import logging
from datetime import timedelta

from django.utils import timezone

from accounts.models import User
from core.services.dev_community.predictive_models import ModelSet
from core.services.dev_community.users import AVA, BEN, CLEO, DAN
from predictions.models import ModelComment, PredictiveModel
from predictions.services.comments import report_comment

logger = logging.getLogger(__name__)


def _add(
    model: PredictiveModel,
    author: User,
    body: str,
    age: timedelta,
    parent: ModelComment | None = None,
) -> ModelComment:
    """Create one comment stamped ``age`` ago."""
    comment = ModelComment.objects.create(
        model=model, author=author, parent=parent, body=body
    )
    ModelComment.objects.filter(pk=comment.pk).update(created_at=timezone.now() - age)
    comment.refresh_from_db()
    return comment


def seed_comments(users: dict[str, User], models: ModelSet) -> int:
    """Comment on each locked demo model that has no comments yet; return the total."""
    ava, ben, cleo, dan = users[AVA], users[BEN], users[CLEO], users[DAN]
    scripts: list[tuple[PredictiveModel | None, list[tuple[User, str]]]] = [
        (
            models.main,
            [
                (ben, "Locked before the season and still honest. Respect."),
                (cleo, "How does it treat teams with only one game played?"),
                (dan, "Great scorecard. The accuracy chart is easy to read."),
            ],
        ),
        (
            models.fork,
            [(cleo, "Is the extra home-field edge helping or just noise?")],
        ),
        (models.ledger, [(dan, "A win-only recipe is hard to beat for its size.")]),
    ]
    for model, lines in scripts:
        if model is None or ModelComment.objects.filter(model=model).exists():
            continue
        made = [
            _add(model, author, body, timedelta(hours=6 * (len(lines) - i)))
            for i, (author, body) in enumerate(lines)
        ]
        if model is models.main:
            _add(
                model,
                ava,
                "It only uses games before kickoff, so early weeks are thin.",
                timedelta(hours=2),
                parent=made[1],
            )
            spam = _add(
                model, dan, "Buy followers at example.invalid", timedelta(hours=1)
            )
            report_comment(ben, spam)
    return ModelComment.objects.filter(model__in=list(models.all)).count()
