"""The graded outcome of one model's pick for one game."""

from typing import override

from django.db import models
from django.db.models import Q

from predictions.models.pick import Pick
from predictions.models.predictive_model import PredictiveModel
from stats.models import Game


class ExclusionReason(models.TextChoices):
    """Why a game does not count toward a model's grades."""

    NO_PICK = "no_pick", "The model made no pick"
    MISSED_LOCK = "missed_lock", "The lock window was missed"
    VOIDED = "voided", "The game has no winner"
    PICK_VOIDED = "pick_voided", "The pick was voided by a schedule change"


class GradeResult(models.Model):
    """One row per model and game, written by grading and safe to rewrite.

    A graded row has a final score and every metric. An excluded row has an
    ``exclusion_reason`` and no metrics, so it is counted nowhere but still
    explains why the game is missing. ``pick`` is null only for a missed lock,
    where no pick row exists.

    Margins are home minus away (ADR 0006). The Vegas and poll fields come
    from the values copied onto the pick at lock time, so grading never looks
    at a line or poll that arrived later. ``None`` on a baseline field means
    that baseline made no call.
    """

    model = models.ForeignKey(
        PredictiveModel, on_delete=models.PROTECT, related_name="grade_results"
    )
    game = models.ForeignKey(Game, on_delete=models.PROTECT, related_name="+")
    pick = models.OneToOneField(
        Pick,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="grade_result",
    )
    exclusion_reason = models.CharField(
        max_length=12, choices=list(ExclusionReason.choices), blank=True
    )
    score_hash = models.CharField(max_length=64)
    home_points = models.PositiveSmallIntegerField(null=True, blank=True)
    away_points = models.PositiveSmallIntegerField(null=True, blank=True)
    actual_margin = models.SmallIntegerField(null=True, blank=True)
    su_correct = models.BooleanField(null=True, blank=True)
    abs_margin_error = models.FloatField(null=True, blank=True)
    brier = models.FloatField(null=True, blank=True)
    log_loss = models.FloatField(null=True, blank=True)
    close_game = models.BooleanField(null=True, blank=True)
    vegas_favorite_home = models.BooleanField(null=True, blank=True)
    vegas_favorite_won = models.BooleanField(null=True, blank=True)
    agreed_with_vegas = models.BooleanField(null=True, blank=True)
    ap_pick_home = models.BooleanField(null=True, blank=True)
    ap_pick_won = models.BooleanField(null=True, blank=True)
    cfp_pick_home = models.BooleanField(null=True, blank=True)
    cfp_pick_won = models.BooleanField(null=True, blank=True)
    baseline_won = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Whether each computer-rating or BCS-style call was right: "
            "baseline key to True or False. No call is absent."
        ),
    )

    class Meta:
        """One result per model and game; graded rows carry their outcome."""

        ordering = ("game_id", "model_id")
        constraints = (
            models.UniqueConstraint(
                fields=("model", "game"), name="grade_result_unique"
            ),
            models.CheckConstraint(
                condition=(Q(exclusion_reason="") & Q(su_correct__isnull=False))
                | (~Q(exclusion_reason="") & Q(su_correct__isnull=True)),
                name="grade_result_reason_matches_outcome",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the model, game and outcome."""
        outcome = self.exclusion_reason or (
            "correct" if self.su_correct is True else "wrong"
        )
        return f"{self.model_id} game {self.game_id}: {outcome}"

    @property
    def excluded(self) -> bool:
        """Return True when the game does not count toward grades."""
        return bool(self.exclusion_reason)
