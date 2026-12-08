"""The predictive leaderboard: one row per owner, best qualifying model first.

Reads the season summaries only (``ModelSeasonSummary``, E9-05), so it never
touches ``GradeResult`` and follows re-grades through the summary refresh.
Only ``instance_public`` models are listed; a ``link_only`` model never is.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass, field

from django.db.models import Sum

from core.services import runtime_settings
from predictions.models import ModelSeasonSummary, PredictiveModel
from rankings.models import Visibility

logger = logging.getLogger(__name__)

MIN_GRADED_KEY = "PREDICTIVE_LEADERBOARD_MIN_GRADED"
ALL_SEASONS = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelRecord:
    """One model's graded record for the chosen season (or all seasons)."""

    model: PredictiveModel
    graded: int
    su_correct: int
    close_graded: int
    close_su_correct: int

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


def _records(season: str) -> list[ModelRecord]:
    """Return a record per public model with graded games in ``season``."""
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
        )
        if row["n_graded"]
    }
    models = PredictiveModel.objects.filter(pk__in=totals).select_related("owner")
    return [
        ModelRecord(
            model=m,
            graded=totals[m.pk]["n_graded"],
            su_correct=totals[m.pk]["n_su"],
            close_graded=totals[m.pk]["n_close"],
            close_su_correct=totals[m.pk]["n_close_su"],
        )
        for m in models
    ]


def _rows(records: list[ModelRecord]) -> list[OwnerRow]:
    """Group records by owner and rank the owners by their best model."""
    by_owner: dict[object, list[ModelRecord]] = defaultdict(list)
    for record in records:
        # A deleted owner's models stand alone: they share no real owner.
        owner = record.model.owner_id or ("gone", record.model.pk)
        by_owner[owner].append(record)
    groups = [
        sorted(g, key=lambda r: r.sort_key, reverse=True) for g in by_owner.values()
    ]
    groups.sort(key=lambda g: g[0].sort_key, reverse=True)
    return [
        OwnerRow(
            rank=i,
            owner_name=_owner_name(g[0].model),
            best=g[0],
            others=tuple(g[1:]),
        )
        for i, g in enumerate(groups, start=1)
    ]


def build_leaderboard(season: str) -> Leaderboard:
    """Build the leaderboard for ``season`` (a year, or ``ALL_SEASONS``).

    A model qualifies with at least ``min_graded()`` graded games. An owner is
    ranked by their best qualifying model; an owner with none appears in the
    provisional list by their best model, and their other versions are never
    mixed across the two lists.
    """
    threshold = min_graded()
    records = _records(season)
    qualifying = [r for r in records if r.graded >= threshold]
    qualifying_owners = {r.model.owner_id for r in qualifying if r.model.owner_id}
    provisional = [
        r
        for r in records
        if r.graded < threshold and r.model.owner_id not in qualifying_owners
    ]
    logger.debug("Leaderboard %r: %s ranked records", season, len(qualifying))
    return Leaderboard(
        ranked=_rows(qualifying), provisional=_rows(provisional), min_graded=threshold
    )
