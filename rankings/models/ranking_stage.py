"""One named step of a multi-step ranking, and the terms that feed it."""

from decimal import Decimal
from typing import TYPE_CHECKING, override

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from rankings.models.ranking_config import MAX_FORMULA_LENGTH, RankingConfig
from stats.models import StatDefinition, StatEntity

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager


class RankingStage(models.Model):
    """A named stage of a multi-step ranking (docs/multi-step-rankings.md).

    A stage is one of three things, told apart by what it holds:

    - a **formula** stage has ``formula`` and no terms;
    - a **stats** stage has terms that name stats (a weighted recipe);
    - a **combine** stage has terms that name earlier stages.

    ``position`` orders the stages. A combine stage may read only stages with a
    lower position, so the graph can never hold a cycle, and the last stage is
    the ranking's result.
    """

    config = models.ForeignKey(
        RankingConfig, on_delete=models.CASCADE, related_name="stages"
    )
    position = models.PositiveSmallIntegerField(default=0)
    name = models.CharField(max_length=60)
    formula = models.CharField(max_length=MAX_FORMULA_LENGTH, blank=True)

    terms: RelatedManager[StageTerm]

    class Meta:
        """Ordering and integrity rules."""

        ordering = ("config", "position")
        constraints = (
            models.UniqueConstraint(
                fields=("config", "position"), name="ranking_stage_unique_position"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the stage's name."""
        return str(self.name)


class StageTerm(models.Model):
    """A weighted input to a stage: a stat, or the output of an earlier stage.

    Exactly one of ``stat`` and ``input_stage`` is set. For a stat the weight
    works as in a weighted ranking; for a stage it is that stage's share of the
    combination.
    """

    stage = models.ForeignKey(
        RankingStage, on_delete=models.CASCADE, related_name="terms"
    )
    position = models.PositiveSmallIntegerField(default=0)
    # Stat definitions are never deleted (ADR 0005), so PROTECT is a safety net.
    stat = models.ForeignKey(
        StatDefinition,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="stage_terms",
    )
    input_stage = models.ForeignKey(
        RankingStage,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="used_by",
    )
    weight = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=Decimal(1),
        validators=[MinValueValidator(Decimal("0.0001"))],
    )

    class Meta:
        """Ordering and integrity rules."""

        ordering = ("stage", "position")
        constraints = (
            models.CheckConstraint(
                condition=Q(stat__isnull=False, input_stage__isnull=True)
                | Q(stat__isnull=True, input_stage__isnull=False),
                name="stage_term_one_input",
            ),
            models.CheckConstraint(
                condition=Q(weight__gt=Decimal(0)), name="stage_term_weight_positive"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return what the term reads and its weight."""
        return f"{self.label} x {self.weight.normalize():f}"

    @property
    def label(self) -> str:
        """Return the stat's key or the earlier stage's name."""
        if self.stat is not None:
            return str(self.stat.key)
        return str(self.input_stage.name) if self.input_stage is not None else ""

    @override
    def clean(self) -> None:
        """Allow team stats only, and only stages of the same ranking."""
        super().clean()
        if self.stat is not None and self.stat.entity != StatEntity.TEAM:
            raise ValidationError({"stat": "Rankings use team stats only."})
        if (
            self.input_stage is not None
            and self.input_stage.config_id != self.stage.config_id
        ):
            raise ValidationError({"input_stage": "Use a stage of the same ranking."})
