"""A member's official ballot for one season: the ranking they vote with."""

from typing import override

from django.conf import settings
from django.db import models

from rankings.models.ranking_config import RankingConfig


class Ballot(models.Model):
    """The ranking a member designates as their ballot for a season.

    One per member and season. The group poll reads the ranking when a week's
    poll is built and keeps a copy (``GroupPollBallot``), so changing or
    deleting the ranking later never touches a past poll.
    """

    voter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ballots"
    )
    season = models.ForeignKey(
        "stats.Season", on_delete=models.CASCADE, related_name="ballots"
    )
    # Cleared, not cascaded, if the ranking is deleted: the member simply has no ballot.
    ranking = models.ForeignKey(
        RankingConfig,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ballots",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """One ballot per member and season."""

        ordering = ("season", "voter")
        constraints = (
            models.UniqueConstraint(
                fields=("voter", "season"), name="ballot_one_per_voter_season"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the voter and season."""
        return f"Ballot {self.voter_id} {self.season_id}"
