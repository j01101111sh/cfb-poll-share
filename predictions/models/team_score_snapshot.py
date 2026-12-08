"""One team's composite score for one game, frozen when the pick was made."""

from typing import override

from django.db import models

from predictions.models.predictive_model import PredictiveModel
from stats.models import Game, SyncRun, TeamSeason


class TeamScoreSnapshot(models.Model):
    """What a model thought of one team going into one game.

    The score comes from the model's frozen recipe and only from games that
    kicked off before ``cutoff`` (never after the game being predicted).
    ``score`` is null when the team could not be scored, for example in week 1
    when it has no earlier games; the pick for that game is then a ``no_pick``.
    ``sync_run`` is the data version: the newest non-status sync run for the
    season when the snapshot was made.

    Rows are only ever added.
    """

    model = models.ForeignKey(
        PredictiveModel, on_delete=models.PROTECT, related_name="score_snapshots"
    )
    game = models.ForeignKey(
        Game, on_delete=models.PROTECT, related_name="score_snapshots"
    )
    team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="score_snapshots"
    )
    score = models.FloatField(
        null=True,
        blank=True,
        help_text="The composite in the model's normalization. Blank if unscored.",
    )
    components = models.JSONField(
        default=dict,
        help_text="Each stat's contribution, imputed and unavailable stats.",
    )
    cutoff = models.DateTimeField(
        help_text="Only games that kicked off before this moment were counted."
    )
    sync_run = models.ForeignKey(
        SyncRun,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The data version: latest sync run for the season at the time.",
    )
    lock_number = models.PositiveSmallIntegerField(
        default=1,
        help_text="1 for the first lock of the game; 2 and up after a void "
        "and re-lock (E8-06).",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """One snapshot per model, game, team and lock."""

        ordering = ("game_id", "team_season_id")
        constraints = (
            models.UniqueConstraint(
                fields=("model", "game", "team_season", "lock_number"),
                name="team_score_snapshot_unique",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the model, game and score."""
        return f"{self.model_id} game {self.game_id} team {self.team_season_id}"
