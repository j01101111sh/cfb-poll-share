"""A bracket a member filled in by hand, entered in the playoff pool (#503)."""

from typing import TYPE_CHECKING, override

from django.conf import settings
from django.db import models

from predictions.models.playoff_field import PlayoffField
from rankings.models import Visibility
from stats.models import TeamSeason

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager


class HumanBracket(models.Model):
    """One member's hand-made bracket for one playoff field.

    This is deliberately not a ``PredictiveModel`` and has no model behind it
    (ADR 0015): it never reaches the predictive leaderboard. Its picks can
    change until the field's ``lock_at``, the same moment model brackets lock,
    and are never written after it. Only the owner edits it.
    """

    # Kept null if the owner is deleted so the record survives (ADR 0005).
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="human_brackets",
    )
    field = models.ForeignKey(
        PlayoffField, on_delete=models.PROTECT, related_name="human_brackets"
    )
    slug = models.SlugField(max_length=100, unique=True, editable=False)
    name = models.CharField(max_length=120)
    visibility = models.CharField(
        max_length=16,
        choices=list(Visibility.choices),
        default=Visibility.LINK_ONLY,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Reverse side of ``HumanBracketPick.bracket``, declared for the type checker.
    picks: RelatedManager[HumanBracketPick]

    class Meta:
        """A member has one entry per playoff field."""

        ordering = ("-created_at", "-id")
        constraints = (
            models.UniqueConstraint(
                fields=("owner", "field"), name="human_bracket_one_per_owner"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the slug."""
        return str(self.slug)


class HumanBracketPick(models.Model):
    """The team a member picked to win one game of their bracket."""

    bracket = models.ForeignKey(
        HumanBracket, on_delete=models.CASCADE, related_name="picks"
    )
    slot = models.CharField(max_length=40)
    picked_team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        """One pick per slot."""

        ordering = ("id",)
        constraints = (
            models.UniqueConstraint(
                fields=("bracket", "slot"), name="human_bracket_pick_unique_slot"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the bracket and slot."""
        return f"{self.bracket_id} {self.slot}"
