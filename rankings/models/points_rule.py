"""One rule of a game-points scheme: when a team earns points in a game."""

from decimal import Decimal
from typing import Any, cast, override

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from rankings.models.ranking_config import RankingConfig
from stats.models import (
    Classification,
    Conference,
    PollType,
    StatDefinition,
    StatEntity,
)

# The widest margin a "close loss" condition may name, and the builder's default.
MAX_CLOSE_LOSS_MARGIN = 100
DEFAULT_CLOSE_LOSS_MARGIN = 8
# The most points one rule may award or take away in a single game.
MAX_RULE_POINTS = Decimal(1000)


class RuleKind(models.TextChoices):
    """What a rule looks at in a game."""

    WIN = "win", "Win the game"
    LOSS = "loss", "Lose the game"
    STAT_THRESHOLD = "stat_threshold", "Reach a stat level"
    STAT_VS_OPPONENT = "stat_vs_opponent", "Beat the opponent in a stat"
    MARGIN_BAND = "margin_band", "Score margin in a range"
    ANY = "any", "Any game (catch-all)"


class ResultCondition(models.TextChoices):
    """The result a rule may also require."""

    WIN = "win", "The team won"
    LOSS = "loss", "The team lost"


class OpponentGroup(models.TextChoices):
    """The conference group a rule may require of the opponent."""

    POWER_4 = "p4", "Power 4"
    GROUP_OF_5 = "g5", "Group of Five"
    CONFERENCE = "conf", "One conference"


class OpponentLevel(models.TextChoices):
    """The division a rule may require of the opponent."""

    FBS = Classification.FBS.value, "FBS"
    FCS = Classification.FCS.value, "FCS"


class Venue(models.TextChoices):
    """Where the game was played, from the team's side."""

    HOME = "home", "At home"
    AWAY = "away", "Away"
    NEUTRAL = "neutral", "At a neutral site"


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

    The condition fields narrow when a rule applies: every one that is set must
    hold. Rules sharing a ``tier`` are alternatives, and only the first that
    applies (by ``position``) earns points; rules with no tier add up.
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
    tier = models.PositiveSmallIntegerField(null=True, blank=True)
    result = models.CharField(
        max_length=4, choices=list(ResultCondition.choices), blank=True
    )
    opponent_winning_record = models.BooleanField(default=False)
    opponent_group = models.CharField(
        max_length=4, choices=list(OpponentGroup.choices), blank=True
    )
    opponent_conference = models.ForeignKey(
        Conference,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="points_rules",
    )
    opponent_level = models.CharField(
        max_length=3, choices=list(OpponentLevel.choices), blank=True
    )
    opponent_poll = models.CharField(
        max_length=20, choices=list(PollType.choices), blank=True
    )
    opponent_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    # The opponent's conference strength, a share from 0 to 1.
    opponent_strength = models.CharField(
        max_length=3,
        choices=[(c.value, c.label) for c in THRESHOLD_COMPARISONS],
        blank=True,
    )
    opponent_strength_level = models.FloatField(null=True, blank=True)
    venue = models.CharField(max_length=7, choices=list(Venue.choices), blank=True)
    # Lost by 1 to this many points.
    close_loss_margin = models.PositiveSmallIntegerField(null=True, blank=True)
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
        errors.update(self._condition_errors())
        if errors:
            raise ValidationError(cast("dict[str, Any]", errors))

    def _condition_errors(self) -> dict[str, str]:
        """Return the problems with the condition fields, keyed by field."""
        errors: dict[str, str] = {}
        named = self.opponent_group == OpponentGroup.CONFERENCE
        if named != (self.opponent_conference_id is not None):
            errors["opponent_conference"] = "Name a conference only for one conference."
        if bool(self.opponent_poll) != (self.opponent_rank is not None):
            errors["opponent_rank"] = "Give both a poll and a rank, or neither."
        if bool(self.opponent_strength) != (self.opponent_strength_level is not None):
            errors["opponent_strength_level"] = "Give both a comparison and a level."
        elif self.opponent_strength and (
            self.opponent_strength not in THRESHOLD_COMPARISONS
            or self.opponent_strength_level is None
            or not 0 <= self.opponent_strength_level <= 1
        ):
            errors["opponent_strength_level"] = "Give a level from 0 to 1."
        margin = self.close_loss_margin
        if margin is not None and not 1 <= margin <= MAX_CLOSE_LOSS_MARGIN:
            errors["close_loss_margin"] = "Give a margin of at least 1 point."
        elif margin is not None and (
            self.kind == RuleKind.WIN or self.result == ResultCondition.WIN
        ):
            errors["close_loss_margin"] = "A win cannot also be a close loss."
        if self.result and self.kind in (RuleKind.WIN, RuleKind.LOSS):
            errors["result"] = "This kind of rule already sets the result."
        return errors
