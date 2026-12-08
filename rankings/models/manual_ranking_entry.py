"""One team in a hand-ordered ranking."""

from typing import override

from django.db import models
from django.db.models import Q

from rankings.models.ranking_config import RankingConfig

# The longest note an owner can attach to a team.
MAX_NOTE_LENGTH = 280


class ManualRankingEntry(models.Model):
    """A team at a position in a hand-ordered ranking.

    Positions are 1, 2, 3 ... with no gaps; the owner's save rewrites them all,
    so there is no unique constraint on ``position`` to trip over mid-reorder.
    """

    config = models.ForeignKey(
        RankingConfig, on_delete=models.CASCADE, related_name="manual_entries"
    )
    team = models.ForeignKey(
        "stats.Team", on_delete=models.PROTECT, related_name="manual_ranking_entries"
    )
    position = models.PositiveSmallIntegerField()
    note = models.CharField(max_length=MAX_NOTE_LENGTH, blank=True)
    # Human-assisted rankings only. ``computed_rank`` is the base ranking's place
    # when the copy was made (never edited, so the human effect stays visible);
    # a pinned team holds its slot while other teams are moved.
    computed_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    pinned = models.BooleanField(default=False)

    class Meta:
        """Ordering and integrity rules."""

        ordering = ("config", "position")
        constraints = (
            models.UniqueConstraint(
                fields=("config", "team"), name="manual_entry_unique_team"
            ),
            models.CheckConstraint(
                condition=Q(position__gte=1), name="manual_entry_position_positive"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the position and team."""
        return f"{self.position}. {self.team}"
