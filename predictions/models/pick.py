"""A model's pick for one game, with everything known when it was made."""

from typing import override

from django.db import models
from django.db.models import Q

from predictions.models.predictive_model import PredictiveModel
from predictions.models.team_score_snapshot import TeamScoreSnapshot
from stats.models import Game, Poll, SyncRun


class PickStatus(models.TextChoices):
    """Whether the model made a call."""

    PICK = "pick", "Pick"
    NO_PICK = "no_pick", "No pick"


class NoPickReason(models.TextChoices):
    """Why a game got no pick. A guess is never made instead."""

    HOME_UNSCORED = "home_unscored", "No score for the home team"
    AWAY_UNSCORED = "away_unscored", "No score for the away team"
    BOTH_UNSCORED = "both_unscored", "No score for either team"


class VoidReason(models.TextChoices):
    """Why a locked pick was voided (E8-06). A voided pick is never graded."""

    CANCELLED = "cancelled", "Game cancelled"
    REMOVED = "removed", "Game dropped from the schedule"
    POSTPONED = "postponed", "Game postponed"
    LOCKED_LATE = "locked_late", "Kickoff moved to before the pick was made"


class Pick(models.Model):
    """One pick (or one honest ``no_pick``) per model and game.

    Margin is home minus away, in points, as in ADR 0006. The consensus line
    and the poll ranks are copied by value as they stood when the pick was
    made, so later syncs cannot change what the pick saw. ``k``, ``sigma`` and
    ``params_fitted`` are the margin parameters used, so the forecast can be
    reproduced. Rows are only ever added. The one change a row ever gets is
    being voided (``voided_at`` and ``void_reason``, set once, E8-06): a voided
    pick is kept for the record, never graded, and a new pick may take its
    place if the game is re-locked before its new kickoff.

    ``locked_deadline`` is the lock deadline of the game when the pick was made,
    so a later move of the kickoff can be told apart from no move at all.
    """

    class FavoriteSide(models.TextChoices):
        """Which side the line favored."""

        HOME = "home", "Home"
        AWAY = "away", "Away"

    model = models.ForeignKey(
        PredictiveModel, on_delete=models.PROTECT, related_name="picks"
    )
    game = models.ForeignKey(Game, on_delete=models.PROTECT, related_name="picks")
    status = models.CharField(max_length=10, choices=list(PickStatus.choices))
    no_pick_reason = models.CharField(
        max_length=20, choices=list(NoPickReason.choices), blank=True
    )
    home_snapshot = models.ForeignKey(
        TeamScoreSnapshot, on_delete=models.PROTECT, related_name="+"
    )
    away_snapshot = models.ForeignKey(
        TeamScoreSnapshot, on_delete=models.PROTECT, related_name="+"
    )
    margin = models.FloatField(null=True, blank=True)
    pick_home = models.BooleanField(null=True, blank=True)
    home_win_probability = models.FloatField(null=True, blank=True)
    toss_up = models.BooleanField(default=False)
    hfa_applied = models.FloatField(
        help_text="Home-field points in the margin: zero at a neutral site."
    )
    k = models.FloatField(null=True, blank=True)
    sigma = models.FloatField(null=True, blank=True)
    params_fitted = models.BooleanField(null=True, blank=True)
    # The consensus line when the pick was made. Home-side, negative favors home.
    line_spread = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True
    )
    line_favorite = models.CharField(
        max_length=4, choices=list(FavoriteSide.choices), blank=True
    )
    line_provider = models.CharField(
        max_length=50,
        blank=True,
        help_text="A provider's name, or median:N when N providers were averaged.",
    )
    line_fetched_at = models.DateTimeField(null=True, blank=True)
    ap_poll = models.ForeignKey(
        Poll, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cfp_poll = models.ForeignKey(
        Poll, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    home_ap_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    away_ap_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    home_cfp_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    away_cfp_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    baseline_calls = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Computer-rating and BCS-style calls when the pick was made: "
            "baseline key to True for home, False for away. No call is absent."
        ),
    )
    sync_run = models.ForeignKey(
        SyncRun, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    locked_deadline = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(
        max_length=20, choices=list(VoidReason.choices), blank=True
    )

    class Meta:
        """One live pick per model and game; a pick has its numbers, a no_pick a reason."""

        ordering = ("game_id", "model_id")
        constraints = (
            # A voided pick stays on record, so only live picks are unique.
            models.UniqueConstraint(
                fields=("model", "game"),
                condition=Q(voided_at__isnull=True),
                name="pick_unique",
            ),
            models.CheckConstraint(
                condition=(Q(voided_at__isnull=True) & Q(void_reason=""))
                | (Q(voided_at__isnull=False) & ~Q(void_reason="")),
                name="pick_void_fields_together",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="pick")
                    & Q(margin__isnull=False)
                    & Q(pick_home__isnull=False)
                    & Q(home_win_probability__isnull=False)
                    & Q(no_pick_reason="")
                )
                | (
                    Q(status="no_pick")
                    & Q(margin__isnull=True)
                    & Q(pick_home__isnull=True)
                    & Q(home_win_probability__isnull=True)
                    & ~Q(no_pick_reason="")
                ),
                name="pick_status_matches_fields",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the model, game and status."""
        return f"{self.model_id} game {self.game_id}: {self.status}"
