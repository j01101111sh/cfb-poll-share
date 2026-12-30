"""Season and weekly result summaries built from ``GradeResult`` (E9-05).

Both the incremental path and the full rebuild call :func:`_week_counts`, which
reads ``GradeResult`` with one grouped query. Incremental updates recompute
only the weeks a grading run touched (and the season rows they roll up into),
so a re-grade after a score correction replaces the old numbers rather than
adding to them. A rebuild is the same computation over every week, which is why
the two paths agree.
"""

import logging
from collections.abc import Iterable
from typing import Any

from django.db import transaction
from django.db.models import Count, Q, QuerySet, Sum

from predictions.models import (
    GradeResult,
    ModelSeasonSummary,
    ModelWeekSummary,
    ResultCounts,
)
from stats.models import Game, SeasonType

logger = logging.getLogger(__name__)

# Fields summed to turn weeks into a season or a running total.
COUNT_FIELDS: tuple[str, ...] = tuple(
    f.name for f in ResultCounts._meta.get_fields() if f.name != "updated_at"
)

_WeekKey = tuple[int, int, str, int]  # model, season, season type, week


def _aggregates() -> dict[str, Any]:
    """Return the grouped aggregate expressions, one per count field.

    Names are prefixed ``n_`` so they never shadow a ``GradeResult`` field that
    the filters read.
    """
    graded = Q(su_correct__isnull=False)
    right = Q(su_correct=True)
    return {
        "n_graded": Count("pk", filter=graded),
        "n_su_correct": Count("pk", filter=right),
        "n_close_graded": Count("pk", filter=graded & Q(close_game=True)),
        "n_close_su_correct": Count("pk", filter=right & Q(close_game=True)),
        "n_excluded": Count("pk", filter=~Q(exclusion_reason="")),
        "n_vegas_disagree_games": Count("pk", filter=Q(agreed_with_vegas=False)),
        "n_vegas_disagree_model_won": Count(
            "pk", filter=Q(agreed_with_vegas=False) & right
        ),
        "n_vegas_games": Count(
            "pk", filter=Q(vegas_favorite_won__isnull=False) & graded
        ),
        "n_vegas_model_correct": Count(
            "pk", filter=Q(vegas_favorite_won__isnull=False) & right
        ),
        "n_vegas_baseline_correct": Count("pk", filter=Q(vegas_favorite_won=True)),
        "n_ap_games": Count("pk", filter=Q(ap_pick_won__isnull=False) & graded),
        "n_ap_model_correct": Count("pk", filter=Q(ap_pick_won__isnull=False) & right),
        "n_ap_baseline_correct": Count("pk", filter=Q(ap_pick_won=True)),
        "n_cfp_games": Count("pk", filter=Q(cfp_pick_won__isnull=False) & graded),
        "n_cfp_model_correct": Count(
            "pk", filter=Q(cfp_pick_won__isnull=False) & right
        ),
        "n_cfp_baseline_correct": Count("pk", filter=Q(cfp_pick_won=True)),
    }


def _week_counts(results: QuerySet[GradeResult]) -> dict[_WeekKey, dict[str, int]]:
    """Return count fields per (model, season, season type, week) for ``results``."""
    rows = (
        results.values("model_id", "game__season_id", "game__season_type", "game__week")
        .order_by()
        .annotate(**_aggregates())
    )
    counts: dict[_WeekKey, dict[str, int]] = {}
    for row in rows:
        key = (
            row["model_id"],
            row["game__season_id"],
            row["game__season_type"],
            row["game__week"],
        )
        counts[key] = {name: row[f"n_{name}"] for name in COUNT_FIELDS}
    return counts


def _upsert_weeks(counts: dict[_WeekKey, dict[str, int]]) -> None:
    """Create or replace the week rows with one statement."""
    ModelWeekSummary.objects.bulk_create(
        [
            ModelWeekSummary(
                model_id=model_id,
                season_id=season_id,
                season_type=season_type,
                week=week,
                **values,
            )
            # Sorted so that concurrent gradings lock shared rows in one order.
            for (model_id, season_id, season_type, week), values in sorted(
                counts.items()
            )
        ],
        update_conflicts=True,
        unique_fields=["model", "season", "season_type", "week"],
        update_fields=[*COUNT_FIELDS, "updated_at"],
    )


def _roll_up_seasons(pairs: set[tuple[int, int]]) -> None:
    """Set each (model, season) row to the sum of its week rows.

    Every pair must have week rows, as the pairs just upserted do.
    """
    if not pairs:
        return
    rows = (
        ModelWeekSummary.objects.filter(
            model_id__in={model_id for model_id, _ in pairs},
            season_id__in={season_id for _, season_id in pairs},
        )
        .values("model_id", "season_id")
        .order_by("model_id", "season_id")
        .annotate(**{f"n_{name}": Sum(name) for name in COUNT_FIELDS})
    )
    ModelSeasonSummary.objects.bulk_create(
        [
            ModelSeasonSummary(
                model_id=row["model_id"],
                season_id=row["season_id"],
                **{name: row[f"n_{name}"] for name in COUNT_FIELDS},
            )
            for row in rows
            if (row["model_id"], row["season_id"]) in pairs
        ],
        update_conflicts=True,
        unique_fields=["model", "season"],
        update_fields=[*COUNT_FIELDS, "updated_at"],
    )


def refresh_game(game: Game) -> int:
    """Recompute the summaries a game's results feed; return week rows written.

    Call this after grading a game. For each model with a result on the game it
    recomputes that model's week from ``GradeResult`` (replacing, never adding
    to, the stored row) and re-sums the season from its week rows.
    """
    model_ids = set(
        GradeResult.objects.filter(game=game).values_list("model_id", flat=True)
    )
    with transaction.atomic():
        counts = _week_counts(
            GradeResult.objects.filter(
                model_id__in=model_ids,
                game__season_id=game.season_id,
                game__season_type=game.season_type,
                game__week=game.week,
            )
        )
        _upsert_weeks(counts)
        _roll_up_seasons({(key[0], key[1]) for key in counts})
    logger.debug("Refreshed %s week summaries for game %s", len(counts), game.pk)
    return len(counts)


def rebuild(
    *, model_ids: Iterable[int] | None = None, season: int | None = None
) -> int:
    """Rebuild summaries from ``GradeResult``; return week rows written.

    With no arguments every model and season is rebuilt. ``model_ids`` and
    ``season`` narrow the rebuild. Stored rows in scope that no result backs any
    more are deleted.
    """
    results = GradeResult.objects.all()
    stored = ModelWeekSummary.objects.all()
    stored_seasons = ModelSeasonSummary.objects.all()
    models = set(model_ids) if model_ids is not None else None
    if models is not None:
        results = results.filter(model_id__in=models)
        stored = stored.filter(model_id__in=models)
        stored_seasons = stored_seasons.filter(model_id__in=models)
    if season is not None:
        results = results.filter(game__season_id=season)
        stored = stored.filter(season_id=season)
        stored_seasons = stored_seasons.filter(season_id=season)
    with transaction.atomic():
        stored.delete()
        stored_seasons.delete()
        counts = _week_counts(results)
        _upsert_weeks(counts)
        _roll_up_seasons({(key[0], key[1]) for key in counts})
    logger.info("Rebuilt %s week summaries", len(counts))
    return len(counts)


def cumulative_through(
    model_id: int, season: int, season_type: str, week: int
) -> dict[str, int]:
    """Return the running totals for a model through the given week.

    Regular-season weeks come before the postseason.
    """
    totals = dict.fromkeys(COUNT_FIELDS, 0)
    order = {SeasonType.REGULAR.value: 0, SeasonType.POSTSEASON.value: 1}
    target = (order.get(season_type, 0), week)
    for row in ModelWeekSummary.objects.filter(model_id=model_id, season_id=season):
        if (order.get(row.season_type, 0), row.week) <= target:
            for name in COUNT_FIELDS:
                totals[name] += getattr(row, name)
    return totals
