"""A forum category that groups threads."""

from typing import TYPE_CHECKING, override

from django.db import models

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager

    from forum.models.thread import Thread


class CategoryAccess(models.TextChoices):
    """Who may read and post in a category."""

    OPEN = "open", "Open: members read and post"
    READ_ONLY = "read_only", "Read-only: members read, only staff post"
    STAFF_ONLY = "staff_only", "Staff only: only staff read and post"


class Category(models.Model):
    """One topic area, such as "Rankings" or "Site feedback".

    Staff manage categories in the admin. The first few are seeded at startup
    (``forum.services.categories``) and never overwritten afterwards.
    """

    slug = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=240, blank=True)
    position = models.PositiveSmallIntegerField(
        default=0, help_text="Lower numbers are listed first."
    )

    access = models.CharField(
        max_length=12,
        choices=CategoryAccess,
        default=CategoryAccess.OPEN,
        help_text="Read-only suits announcements. Staff-only categories are "
        "invisible to members, including their threads in search.",
    )

    # Reverse side of ``Thread.category``, declared so the type checker knows it.
    threads: RelatedManager[Thread]

    class Meta:
        """Ordering and the plural name."""

        ordering = ("position", "name")
        verbose_name_plural = "categories"

    @override
    def __str__(self) -> str:
        """Return the category name."""
        return self.name
