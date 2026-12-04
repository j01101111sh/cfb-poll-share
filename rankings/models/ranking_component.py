"""One weighted stat inside a ranking recipe."""

from decimal import Decimal
from typing import override

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from rankings.models.ranking_config import RankingConfig
from stats.models import StatDefinition, StatEntity


class RankingComponent(models.Model):
    """A stat and its weight in one ranking.

    The weight is always positive. Polarity comes from
    ``StatDefinition.higher_is_better``, so a lower-is-better stat with a
    positive weight still rewards low values.
    """

    config = models.ForeignKey(
        RankingConfig, on_delete=models.CASCADE, related_name="components"
    )
    # Stat definitions are never deleted (ADR 0005), so PROTECT is a safety net.
    stat = models.ForeignKey(
        StatDefinition, on_delete=models.PROTECT, related_name="ranking_components"
    )
    weight = models.DecimalField(max_digits=8, decimal_places=4)

    class Meta:
        """Ordering and integrity rules."""

        ordering = ("config", "stat__key")
        constraints = (
            models.UniqueConstraint(
                fields=("config", "stat"), name="ranking_component_unique_stat"
            ),
            models.CheckConstraint(
                condition=Q(weight__gt=Decimal(0)),
                name="ranking_component_weight_positive",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the stat key and weight."""
        return f"{self.stat.key} x {self.weight}"

    @override
    def clean(self) -> None:
        """Allow team stats only, since a ranking ranks teams."""
        super().clean()
        # Skip when the stat is unset: field validation reports that already.
        if self.stat_id and self.stat.entity != StatEntity.TEAM:
            raise ValidationError({"stat": "Rankings use team stats only."})
