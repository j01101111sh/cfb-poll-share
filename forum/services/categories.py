"""The default forum categories."""

import logging
from dataclasses import dataclass

from forum.models import Category

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class DefaultCategory:
    """One category created on a fresh instance."""

    slug: str
    name: str
    description: str
    position: int


DEFAULT_CATEGORIES: tuple[DefaultCategory, ...] = (
    DefaultCategory(
        slug="announcements",
        name="Announcements",
        description="News and updates about this site.",
        position=5,
    ),
    DefaultCategory(
        slug="general",
        name="General",
        description="College football talk of any kind.",
        position=10,
    ),
    DefaultCategory(
        slug="rankings",
        name="Rankings",
        description="Share and pick apart custom rankings and polls.",
        position=20,
    ),
    DefaultCategory(
        slug="predictive-models",
        name="Predictive models",
        description="How locked models are built and how they are doing.",
        position=30,
    ),
    DefaultCategory(
        slug="site-feedback",
        name="Site feedback",
        description="Bugs, ideas and questions about this site.",
        position=40,
    ),
)


def seed_categories() -> None:
    """Create each default category that is missing.

    A startup hook, so it must be idempotent: existing categories are left as
    they are, which keeps names and order that staff changed in the admin and
    does not bring back a default that staff renamed (its slug stays taken).
    """
    created = 0
    for default in DEFAULT_CATEGORIES:
        _, was_created = Category.objects.get_or_create(
            slug=default.slug,
            defaults={
                "name": default.name,
                "description": default.description,
                "position": default.position,
            },
        )
        created += was_created
    if created:
        logger.info("Created %d default forum categories", created)
