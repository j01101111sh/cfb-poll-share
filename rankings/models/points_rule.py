"""One rule of a game-points scheme: when a team earns points in a game."""

from decimal import Decimal
from typing import Any, cast, override

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from rankings.models.ranking_config import RankingConfig
from stats.models import StatDefinition, StatEntity

# The most points one rule may award or take away in a single game.
MAX_RULE_POINTS = Decimal(1000)


class RuleKind(models.TextChoices):
    """What a rule looks at in a game."""

    WIN = "win", "Win the game"
    LOSS = "loss", "Lose the game"
    STAT_THRESHOLD = "stat_threshold", "Reach a stat level"
    STAT_VS_OPPONENT = "stat_vs_opponent", "Beat the opponent in a stat"
    MARGIN_BAND = "margin_band", "Score margin in a range"


class Comparison(models.TextChoices):
    """How a stat is compared: with a fixed level, or with the opponent's value."""

    AT_LEAST = "gte", "at least"
    AT_MOST = "lte", "at most"
    MORE = "more", "more than the opponent"
    FEWER = "fewer", "fewer than the opponent"


# Which comparisons each stat rule kind accepts.
THRESHOLD_COMPARISONS = (Comparison.AT_LEAST, Comparison.AT_MOST)
OPPONENT_COMPARISONS = (Comparison.MORE, Comparison.FEWER)


class PointsRule(models.Model):
    """One rule of a game-points ranking, worth ``points`` each time it applies.

    A rule is judged separately for each team in each game. ``points`` can be
    negative. Which of the other fields are used depends on ``kind`` (see
    ``docs/game-points-rankings.md``); the rest stay blank.
    """

    config = models.ForeignKey(
        RankingConfig, on_delete=models.CASCADE, related_name="points_rules"
    )
    position = models.PositiveSmallIntegerField(default=0)
    kind = models.CharField(max_length=20, choices=list(RuleKind.choices))
    # Stat rules only; always a stat the box-score sync stores for teams.
    stat = models.ForeignKey(
        StatDefinition,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="points_rules",
    )
    comparison = models.CharField(
        max_length=6, choices=list(Comparison.choices), blank=True
    )
    threshold = models.FloatField(null=True, blank=True)
    # Margin rules only: the team's score minus the opponent's, lower bound
    # inclusive and upper bound exclusive. Either may be blank (no limit).
    margin_min = models.FloatField(null=True, blank=True)
    margin_max = models.FloatField(null=True, blank=True)
    points = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        validators=[
            MinValueValidator(-MAX_RULE_POINTS),
            MaxValueValidator(MAX_RULE_POINTS),
        ],
    )

    class Meta:
        """Ordering."""

        ordering = ("config", "position", "pk")

    @override
    def __str__(self) -> str:
        """Return the rule's kind and points."""
        return f"{self.kind} ({self.points:+})"

    @override
    def clean(self) -> None:
        """Check that the fields a kind needs are present and the rest are blank."""
        super().clean()
        errors: dict[str, ValidationError | str] = {}
        stat_kind = self.kind in (RuleKind.STAT_THRESHOLD, RuleKind.STAT_VS_OPPONENT)
        if stat_kind and self.stat_id is None:
            errors["stat"] = "Choose a stat."
        elif self.stat_id is not None and not stat_kind:
            errors["stat"] = "Leave blank for this kind of rule."
        elif self.stat is not None and self.stat.entity != StatEntity.TEAM:
            errors["stat"] = "Rules use team stats only."
        allowed = {
            RuleKind.STAT_THRESHOLD: THRESHOLD_COMPARISONS,
            RuleKind.STAT_VS_OPPONENT: OPPONENT_COMPARISONS,
        }.get(self.kind, ())
        if self.comparison not in allowed and (allowed or self.comparison):
            errors["comparison"] = "Not allowed for this kind of rule."
        if (self.kind == RuleKind.STAT_THRESHOLD) != (self.threshold is not None):
            errors["threshold"] = "Give a level for a stat-level rule, and only then."
        if self.kind == RuleKind.MARGIN_BAND:
            if self.margin_min is None and self.margin_max is None:
                errors["margin_min"] = "Give a lower limit, an upper limit or both."
            elif (
                self.margin_min is not None
                and self.margin_max is not None
                and self.margin_min >= self.margin_max
            ):
                errors["margin_max"] = "The upper limit must be above the lower one."
        elif self.margin_min is not None or self.margin_max is not None:
            errors["margin_min"] = "Leave blank for this kind of rule."
        if errors:
            raise ValidationError(cast("dict[str, Any]", errors))
