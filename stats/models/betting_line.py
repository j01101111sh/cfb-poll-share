"""One fetched betting line for a game from one provider."""

from typing import override

from django.db import models
from django.utils import timezone

from stats.models.game import Game
from stats.models.sync_run import SyncRun


class BettingLine(models.Model):
    """What one provider offered on a game when we fetched it.

    Rows are only ever added (ADR 0005): a new row is written when a
    provider's numbers differ from its latest stored row, so "the line as of
    time T" is the latest row per provider with ``fetched_at <= T``.

    ``spread`` is from the **home** team's perspective in the betting
    convention: negative means the home team is favored, positive means the
    away team is, and 0 means there is no favorite. The sign is checked against
    CFBD's ``formattedSpread`` at ingest. ``spread_open`` uses the same sign.
    """

    game = models.ForeignKey(Game, on_delete=models.PROTECT, related_name="lines")
    provider = models.CharField(max_length=50)
    fetched_at = models.DateTimeField(default=timezone.now)
    spread = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    spread_open = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True
    )
    total = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    total_open = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True
    )
    home_moneyline = models.IntegerField(null=True, blank=True)
    away_moneyline = models.IntegerField(null=True, blank=True)
    sync_run = models.ForeignKey(
        SyncRun, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        """Model options."""

        ordering = ("game_id", "provider", "fetched_at")
        constraints = (
            models.UniqueConstraint(
                fields=["game", "provider", "fetched_at"],
                name="unique_betting_line_fetch",
            ),
        )
        indexes = (models.Index(fields=["game", "fetched_at"]),)

    @override
    def __str__(self) -> str:
        """Return the game, provider and spread."""
        return f"{self.game_id} {self.provider}: {self.spread}"
