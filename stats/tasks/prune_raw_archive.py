"""Task that applies the raw response archive's retention rule."""

import logging

from django.tasks import task

from stats.services import raw_archive
from stats.services.season import current_season

logger = logging.getLogger(__name__)


@task()
def prune_raw_archive() -> int:
    """Delete archived responses past retention and return how many went."""
    return raw_archive.prune(current_season())
