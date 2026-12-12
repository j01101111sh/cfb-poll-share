"""A member's pin on a team, a conference or a predictive model."""

from typing import override

from django.conf import settings
from django.db import models
from django.db.models import Q


class Favorite(models.Model):
    """One pin: exactly one of ``team``, ``conference`` or ``model`` is set.

    Pins are private to the member who made them and feed their home page
    (``core.services.home_page``). Deleting the member, the team, the conference
    or the model deletes the pin: it holds no history worth keeping.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="favorites",
    )
    team = models.ForeignKey(
        "stats.Team",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    conference = models.ForeignKey(
        "stats.Conference",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    model = models.ForeignKey(
        "predictions.PredictiveModel",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """One target per pin and one pin per member and target."""

        ordering = ("created_at", "pk")
        constraints = (
            models.CheckConstraint(
                condition=(
                    Q(team__isnull=False, conference__isnull=True, model__isnull=True)
                    | Q(team__isnull=True, conference__isnull=False, model__isnull=True)
                    | Q(team__isnull=True, conference__isnull=True, model__isnull=False)
                ),
                name="favorite_exactly_one_target",
            ),
            models.UniqueConstraint(
                fields=("user", "team"),
                condition=Q(team__isnull=False),
                name="favorite_unique_team",
            ),
            models.UniqueConstraint(
                fields=("user", "conference"),
                condition=Q(conference__isnull=False),
                name="favorite_unique_conference",
            ),
            models.UniqueConstraint(
                fields=("user", "model"),
                condition=Q(model__isnull=False),
                name="favorite_unique_model",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the member and the pinned target."""
        return f"favorite of {self.user_id}: {self.team_id or self.conference_id or self.model_id}"
