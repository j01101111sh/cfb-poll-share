"""A forum category that groups threads."""

from typing import TYPE_CHECKING, override

from django.db import models

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager

    from forum.models.thread import Thread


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
