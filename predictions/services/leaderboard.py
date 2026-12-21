"""The predictive leaderboard: one row per owner, best qualifying model first.

Reads the season summaries only (``ModelSeasonSummary``, E9-05), so it never
touches ``GradeResult`` and follows re-grades through the summary refresh.
Only ``instance_public`` models are listed; a ``link_only`` model never is.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass, field

from django.db.models import Q, QuerySet, Sum

from core.services import runtime_settings
from predictions.models import ModelSeasonSummary, PredictiveModel
from rankings.models import RankingConfig, Visibility
from rankings.services.gallery_filter import RankingKind, kind_q

logger = logging.getLogger(__name__)

MIN_GRADED_KEY = "PREDICTIVE_LEADERBOARD_MIN_GRADED"
ALL_SEASONS = ""
SORT_SU = "su"
SORT_VS_VEGAS = "vs_vegas"
SORT_CHOICES: list[tuple[str, str]] = [
    (SORT_SU, "SU accuracy"),
    (SORT_VS_VEGAS, "SU versus Vegas"),
]
STATUS_ACTIVE = "active"
STATUS_RETIRED = "retired"
STATUS_CHOICES: list[tuple[str, str]] = [
    (STATUS_ACTIVE, "Active"),
    (STATUS_RETIRED, "Retired"),
]


@dataclass(frozen=True, slots=True, kw_only=True)
class BoardFilters:
    """Narrowing the leaderboard: all parts are optional.

    ``kind`` is the kind of ranking the model was made from; models carry no
    kind of their own.
    """

    query: str = ""
    kind: RankingKind | None = None
    status: str = ""

    @property
    def active(self) -> bool:
        """Return whether any search or filter narrows the board."""
        return bool(self.query or self.kind or self.status)

    def narrow(self, models: QuerySet[PredictiveModel]) -> QuerySet[PredictiveModel]:
        """Return ``models`` limited to the ones that match."""
        text = self.query.strip()
        if text:
            models = models.filter(
                Q(name__icontains=text)
                | Q(owner__display_name__icontains=text)
                | Q(owner__username__icontains=text)
            )
        if self.kind is not None:
            models = models.filter(
                source_ranking__in=RankingConfig.objects.filter(kind_q(self.kind))
            )
        if self.status == STATUS_RETIRED:
            models = models.filter(retired_at__isnull=False)
        elif self.status == STATUS_ACTIVE:
            models = models.filter(retired_at__isnull=True)
        return models


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelRecord:
    """One model's graded record for the chosen season (or all seasons)."""

    model: PredictiveModel
    graded: int
    su_correct: int
    close_graded: int
    close_su_correct: int
    vegas_games: int = 0
    vegas_model_correct: int = 0
    vegas_baseline_correct: int = 0

    @property
    def vs_vegas(self) -> float | None:
        """Return the model's SU minus the Vegas favorite's SU on the same games.

        Both sides are counted only on the matched subset (games where the model
        picked and Vegas had a favorite), so a model that faced an easier slate
        gains nothing. None when no game was matched.
        """
        if not self.vegas_games:
            return None
        return (self.vegas_model_correct - self.vegas_baseline_correct) / (
            self.vegas_games
        )

    @property
    def su_rate(self) -> float:
        """Return the share of graded games picked right, 0 with none graded."""
        return self.su_correct / self.graded if self.graded else 0.0

    @property
    def close_rate(self) -> float:
        """Return the share of close games picked right, -1 with none (sorts last)."""
        return self.close_su_correct / self.close_graded if self.close_graded else -1.0

    @property
    def sort_key(self) -> tuple[float, float, int]:
        """Return the ranking key: SU accuracy, close-game SU, then graded n."""
        return (self.su_rate, self.close_rate, self.graded)

    @property
    def vegas_sort_key(self) -> tuple[float, int, float]:
        """Return the key for the Vegas ordering: gap, matched n, then SU accuracy.

        A model with no matched games sorts below every model that has some.
        """
        gap = self.vs_vegas
        return (
            gap if gap is not None else float("-inf"),
            self.vegas_games,
            self.su_rate,
        )

    def key_for(self, sort: str) -> tuple[float, ...]:
        """Return the sort key for ``sort`` (``SORT_SU`` or ``SORT_VS_VEGAS``)."""
        return self.vegas_sort_key if sort == SORT_VS_VEGAS else self.sort_key


@dataclass(frozen=True, slots=True, kw_only=True)
class OwnerRow:
    """An owner's best model and their other versions, best first."""

    rank: int
    owner_name: str
    best: ModelRecord
    others: tuple[ModelRecord, ...] = field(default=())


@dataclass(frozen=True, slots=True, kw_only=True)
class Leaderboard:
    """Ranked owners, provisional owners and the threshold in force."""

    ranked: list[OwnerRow]
    provisional: list[OwnerRow]
    min_graded: int
    sort: str = SORT_SU


def min_graded() -> int:
    """Return the graded-game threshold for the instance (E3-05)."""
    return runtime_settings.get_int(MIN_GRADED_KEY)


def season_choices() -> list[tuple[str, str]]:
    """Return the seasons that have summaries, newest first, plus "all"."""
    years = (
        ModelSeasonSummary.objects.filter(model__visibility=Visibility.INSTANCE_PUBLIC)
        .values_list("season_id", flat=True)
        .distinct()
        .order_by("-season_id")
    )
    return [(ALL_SEASONS, "All seasons"), *((str(y), str(y)) for y in years)]


def default_season() -> str:
    """Return the newest season with data, or all seasons when there is none."""
    choices = season_choices()
    return choices[1][0] if len(choices) > 1 else ALL_SEASONS


def _owner_name(model: PredictiveModel) -> str:
    """Return the owner's display name, or a note when the account is gone."""
    return str(model.owner) if model.owner is not None else "Former member"


def _records(season: str, filters: BoardFilters) -> list[ModelRecord]:
    """Return a record per public model with graded games in ``season`` that match ``filters``."""
    summaries = ModelSeasonSummary.objects.filter(
        model__visibility=Visibility.INSTANCE_PUBLIC
    )
    if season != ALL_SEASONS:
        summaries = summaries.filter(season_id=int(season))
    totals = {
        row["model_id"]: row
        for row in summaries.order_by()
        .values("model_id")
        .annotate(
            n_graded=Sum("graded"),
            n_su=Sum("su_correct"),
            n_close=Sum("close_graded"),
            n_close_su=Sum("close_su_correct"),
            n_vegas=Sum("vegas_games"),
            n_vegas_model=Sum("vegas_model_correct"),
            n_vegas_base=Sum("vegas_baseline_correct"),
        )
        if row["n_graded"]
    }
    models = filters.narrow(
        PredictiveModel.objects.filter(pk__in=totals).select_related("owner")
    )
    return [
        ModelRecord(
            model=m,
            graded=totals[m.pk]["n_graded"],
            su_correct=totals[m.pk]["n_su"],
            close_graded=totals[m.pk]["n_close"],
            close_su_correct=totals[m.pk]["n_close_su"],
            vegas_games=totals[m.pk]["n_vegas"],
            vegas_model_correct=totals[m.pk]["n_vegas_model"],
            vegas_baseline_correct=totals[m.pk]["n_vegas_base"],
        )
        for m in models
    ]


def _rows(records: list[ModelRecord], sort: str) -> list[OwnerRow]:
    """Group records by owner and rank the owners by their best model under ``sort``."""
    by_owner: dict[object, list[ModelRecord]] = defaultdict(list)
    for record in records:
        # A deleted owner's models stand alone: they share no real owner.
        owner = record.model.owner_id or ("gone", record.model.pk)
        by_owner[owner].append(record)
    groups = [
        sorted(g, key=lambda r: r.key_for(sort), reverse=True)
        for g in by_owner.values()
    ]
    groups.sort(key=lambda g: g[0].key_for(sort), reverse=True)
    return [
        OwnerRow(
            rank=i,
            owner_name=_owner_name(g[0].model),
            best=g[0],
            others=tuple(g[1:]),
        )
        for i, g in enumerate(groups, start=1)
    ]


def build_leaderboard(
    season: str, sort: str = SORT_SU, filters: BoardFilters | None = None
) -> Leaderboard:
    """Build the leaderboard for ``season`` (a year, or ``ALL_SEASONS``).

    ``sort`` picks the ordering: SU accuracy, or SU versus Vegas (E10-05).
    ``filters`` keeps only matching models, so ranks are among the matches.

    A model qualifies with at least ``min_graded()`` graded games. An owner is
    ranked by their best qualifying model; an owner with none appears in the
    provisional list by their best model, and their other versions are never
    mixed across the two lists.
    """
    threshold = min_graded()
    records = _records(season, filters or BoardFilters())
    qualifying = [r for r in records if r.graded >= threshold]
    qualifying_owners = {r.model.owner_id for r in qualifying if r.model.owner_id}
    provisional = [
        r
        for r in records
        if r.graded < threshold and r.model.owner_id not in qualifying_owners
    ]
    logger.debug("Leaderboard %r: %s ranked records", season, len(qualifying))
    return Leaderboard(
        ranked=_rows(qualifying, sort),
        provisional=_rows(provisional, sort),
        min_graded=threshold,
        sort=sort,
    )
