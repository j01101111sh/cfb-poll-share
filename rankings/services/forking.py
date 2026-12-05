"""Forking: an owned copy of someone else's ranking."""

import logging

from django.db import transaction

from accounts.models import User
from rankings.models import RankingComponent, RankingConfig, Visibility
from rankings.services.access import require_view

logger = logging.getLogger(__name__)


def fork_ranking(user: User, source: RankingConfig) -> RankingConfig:
    """Copy ``source`` and its components into a new ranking owned by ``user``.

    The fork records ``forked_from`` and starts ``link_only`` so it is private
    until its new owner publishes it. Because every scoring option is copied,
    the fork's ``config_hash`` equals the source's until it is edited.

    Raises:
        PermissionDenied: If ``user`` may not open ``source``.
    """
    require_view(user, source)
    with transaction.atomic():
        fork = RankingConfig.objects.create(
            owner=user,
            title=source.title,
            season=source.season,
            cohort=source.cohort,
            conference=source.conference,
            normalization=source.normalization,
            missing_policy=source.missing_policy,
            visibility=Visibility.LINK_ONLY,
            forked_from=source,
        )
        # ``bulk_create`` skips signals, so refresh the hash once afterwards.
        RankingComponent.objects.bulk_create(
            RankingComponent(config=fork, stat_id=c.stat_id, weight=c.weight)
            for c in source.components.all()
        )
        fork.save()
    logger.info("Ranking %s forked from %s by user %s", fork.pk, source.pk, user.pk)
    return fork
