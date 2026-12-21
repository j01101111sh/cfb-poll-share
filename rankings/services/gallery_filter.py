"""Search and filters for the rankings lists (gallery and "my rankings")."""

from dataclasses import dataclass
from enum import StrEnum

from django.db.models import Exists, OuterRef, Q, QuerySet

from predictions.models import PredictiveModel
from rankings.models import Mode, RankingConfig, Visibility


class RankingKind(StrEnum):
    """What a ranking is, using the same precedence as the labels on the list."""

    FORMULA = "formula"
    MANUAL = "manual"
    POINTS = "points"
    STAGED = "staged"
    CONSENSUS = "consensus"
    ADJUSTED = "adjusted"


KIND_CHOICES: list[tuple[str, str]] = [
    (RankingKind.FORMULA.value, "Stat weights or formula"),
    (RankingKind.MANUAL.value, "Hand-ordered"),
    (RankingKind.POINTS.value, "Game points"),
    (RankingKind.STAGED.value, "Multi-step"),
    (RankingKind.CONSENSUS.value, "Consensus"),
    (RankingKind.ADJUSTED.value, "Human-adjusted"),
]

# A consensus ranking is never also called adjusted or hand-ordered, and so on down.
_IS_CONSENSUS = ~Q(combine_method="")
_IS_ADJUSTED = ~_IS_CONSENSUS & Q(adjusted_from__isnull=False)
_PLAIN = ~_IS_CONSENSUS & Q(adjusted_from__isnull=True)


@dataclass(frozen=True, slots=True, kw_only=True)
class GalleryFilters:
    """What the viewer typed or picked: all parts are optional."""

    query: str = ""
    kind: RankingKind | None = None
    predictive: bool = False

    @property
    def active(self) -> bool:
        """Return whether any search or filter narrows the list."""
        return bool(self.query or self.kind or self.predictive)


def parse_kind(value: str | None) -> RankingKind | None:
    """Return the kind named by ``value``, or ``None`` for blank or unknown."""
    try:
        return RankingKind(value)
    except ValueError:
        return None


def kind_q(kind: RankingKind) -> Q:
    """Return the condition that selects rankings of ``kind`` (also used to filter models)."""
    match kind:
        case RankingKind.CONSENSUS:
            return _IS_CONSENSUS
        case RankingKind.ADJUSTED:
            return _IS_ADJUSTED
        case RankingKind.MANUAL:
            return _PLAIN & Q(mode=Mode.MANUAL)
        case RankingKind.POINTS:
            return _PLAIN & Q(mode=Mode.POINTS)
        case RankingKind.STAGED:
            return _PLAIN & Q(mode=Mode.STAGED)
        case RankingKind.FORMULA:
            return _PLAIN & Q(mode=Mode.FORMULA)


def apply_filters(
    queryset: QuerySet[RankingConfig],
    filters: GalleryFilters,
    *,
    viewer_id: int | None,
) -> QuerySet[RankingConfig]:
    """Narrow ``queryset`` by the search text, kind and predictive flag.

    This only ever removes rows, so it cannot show a ranking the caller's
    queryset (``listed_rankings`` or the owner's own) did not already allow.
    The text matches the title and the owner's display name or username,
    ignoring case. "Predictive" counts only models the viewer may see: public
    ones and their own, so a private model never shows through this filter.
    """
    text = filters.query.strip()
    if text:
        queryset = queryset.filter(
            Q(title__icontains=text)
            | Q(owner__display_name__icontains=text)
            | Q(owner__username__icontains=text)
        )
    if filters.kind is not None:
        queryset = queryset.filter(kind_q(filters.kind))
    if filters.predictive:
        seen = Q(visibility=Visibility.INSTANCE_PUBLIC)
        if viewer_id is not None:
            # Guarded: ``owner_id=None`` would match models whose owner is gone.
            seen |= Q(owner_id=viewer_id)
        models = PredictiveModel.objects.filter(source_ranking=OuterRef("pk")).filter(
            seen
        )
        queryset = queryset.filter(Exists(models))
    return queryset
