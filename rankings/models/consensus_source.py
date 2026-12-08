"""One source of a consensus ranking: a poll, a ranking or a computer rating."""

from decimal import Decimal
from typing import override

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from rankings.models.ranking_config import RankingConfig
from stats.models import PollType, RatingSystem


class SourceKind(models.TextChoices):
    """What a consensus source is."""

    POLL = "poll", "Poll"
    RANKING = "ranking", "Ranking"
    RATING = "rating", "Computer rating"


class ConsensusSource(models.Model):
    """A weighted input to a consensus ranking.

    Exactly one of ``poll_type``, ``source`` or ``rating_system`` is set, chosen
    by ``kind``. The source ranking is kept as null if it is deleted, and its
    title at the time is kept in ``source_title`` so the recipe still reads.
    """

    config = models.ForeignKey(
        RankingConfig, on_delete=models.CASCADE, related_name="consensus_sources"
    )
    kind = models.CharField(max_length=8, choices=list(SourceKind.choices))
    poll_type = models.CharField(
        max_length=20, choices=list(PollType.choices), blank=True
    )
    source = models.ForeignKey(
        RankingConfig,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="used_as_source",
    )
    source_title = models.CharField(max_length=120, blank=True)
    rating_system = models.CharField(
        max_length=10, choices=list(RatingSystem.choices), blank=True
    )
    weight = models.DecimalField(
        max_digits=6,
        decimal_places=3,
        default=Decimal(1),
        validators=[MinValueValidator(Decimal("0.001"))],
    )

    class Meta:
        """Ordering and integrity rules."""

        ordering = ("config", "id")
        constraints = (
            models.CheckConstraint(
                condition=(
                    Q(kind="poll") & ~Q(poll_type="") & Q(rating_system="")
                    | Q(kind="rating") & ~Q(rating_system="") & Q(poll_type="")
                    | Q(kind="ranking") & Q(poll_type="") & Q(rating_system="")
                ),
                name="consensus_source_one_kind",
            ),
            models.CheckConstraint(
                condition=Q(weight__gt=0), name="consensus_source_weight_positive"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the label and weight."""
        return f"{self.label} x {self.weight.normalize():f}"

    @property
    def label(self) -> str:
        """Return a name for the source, such as ``AP Top 25`` or ``SP+``."""
        if self.kind == SourceKind.POLL:
            return str(PollType(self.poll_type).label)
        if self.kind == SourceKind.RATING:
            return str(RatingSystem(self.rating_system).label)
        return self.source.title if self.source is not None else self.source_title
