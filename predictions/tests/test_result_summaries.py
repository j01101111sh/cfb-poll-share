"""Tests for season and weekly result summaries (E9-05)."""

from datetime import timedelta
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from predictions.models import (
    ExclusionReason,
    GradeResult,
    ModelSeasonSummary,
    ModelWeekSummary,
    PredictiveModel,
)
from predictions.services import result_summaries
from predictions.services.grading import grade_game, mark_result_voided
from predictions.services.score_hash import final_score_hash
from predictions.tests.factories import (
    GradeResultFactory,
    PickFactory,
    PredictiveModelFactory,
)
from stats.models import Game, SeasonType
from stats.tests.factories import GameFactory, SeasonFactory

pytestmark = pytest.mark.django_db


def _result(model: PredictiveModel, game: Game, **fields: bool | None) -> GradeResult:
    """Create a graded result for ``model`` on ``game`` with the given fields."""
    pick = PickFactory.create(model=model, game=game)
    return GradeResultFactory.create(pick=pick, **fields)


def _snapshot() -> dict[str, list[dict[str, Any]]]:
    """Return every summary row as plain dicts, ignoring ids and timestamps."""
    out: dict[str, list[dict[str, Any]]] = {}
    for name, qs in (
        ("week", ModelWeekSummary.objects.all()),
        ("season", ModelSeasonSummary.objects.all()),
    ):
        rows = list(qs.values())
        for row in rows:
            row.pop("id")
            row.pop("updated_at")
        out[name] = sorted(rows, key=str)
    return out


def test_week_summary_counts_and_matched_subsets() -> None:
    """Baselines are scored only on the games where they made a call."""
    model = PredictiveModelFactory.create()
    season = SeasonFactory.create()
    g1, g2, g3, g4 = (GameFactory.create(season=season, week=3) for _ in range(4))
    _result(
        model, g1, su_correct=True, close_game=True, agreed_with_vegas=False,
        vegas_favorite_won=False, ap_pick_won=True,
    )  # fmt: skip
    _result(
        model, g2, su_correct=False, close_game=False, agreed_with_vegas=True,
        vegas_favorite_won=False,
    )  # fmt: skip
    _result(model, g3, su_correct=True)  # no baseline made a call
    excluded = _result(model, g4)
    GradeResult.objects.filter(pk=excluded.pk).update(
        su_correct=None, exclusion_reason=ExclusionReason.NO_PICK
    )
    result_summaries.rebuild()
    week = ModelWeekSummary.objects.get(model=model, week=3)
    assert (week.graded, week.su_correct, week.excluded) == (3, 2, 1)
    assert (week.close_graded, week.close_su_correct) == (1, 1)
    assert (week.vegas_disagree_games, week.vegas_disagree_model_won) == (1, 1)
    assert (week.vegas_games, week.vegas_model_correct) == (2, 1)
    assert week.vegas_baseline_correct == 0
    assert (week.ap_games, week.ap_model_correct, week.ap_baseline_correct) == (1, 1, 1)
    assert week.cfp_games == 0


def test_season_is_sum_of_weeks_and_cumulative_orders_postseason_last() -> None:
    """A season row sums its weeks; running totals put the postseason last."""
    model = PredictiveModelFactory.create()
    season = SeasonFactory.create()
    for week, kind in ((1, SeasonType.REGULAR), (2, SeasonType.REGULAR),
                       (1, SeasonType.POSTSEASON)):  # fmt: skip
        _result(model, GameFactory.create(season=season, week=week, season_type=kind))
    result_summaries.rebuild()
    assert ModelSeasonSummary.objects.get(model=model).graded == 3
    through = result_summaries.cumulative_through(
        model.pk, season.pk, SeasonType.REGULAR.value, 2
    )
    assert through["graded"] == 2
    through = result_summaries.cumulative_through(
        model.pk, season.pk, SeasonType.POSTSEASON.value, 1
    )
    assert through["graded"] == 3


def test_incremental_matches_rebuild() -> None:
    """Grading game by game gives the same rows as one rebuild."""
    models = PredictiveModelFactory.create_batch(2)
    season = SeasonFactory.create()
    games = [
        GameFactory.create(
            season=season, week=1 + i % 3, completed=True,
            home_points=30 - i, away_points=20 + 2 * i,
        )
        for i in range(6)
    ]  # fmt: skip
    for game in games:
        for model in models:
            PickFactory.create(model=model, game=game, pick_home=bool(game.pk % 2))
    for game in games:
        score_hash = final_score_hash(game)
        assert score_hash is not None
        grade_game(game, score_hash)
    incremental = _snapshot()
    assert incremental["week"]
    result_summaries.rebuild()
    assert _snapshot() == incremental


def test_regrade_replaces_instead_of_adding() -> None:
    """A score correction changes the summary rather than double counting."""
    game = GameFactory.create(completed=True, home_points=30, away_points=20)
    PickFactory.create(game=game, pick_home=True)
    score_hash = final_score_hash(game)
    assert score_hash is not None
    grade_game(game, score_hash)
    assert ModelSeasonSummary.objects.get().su_correct == 1
    game.home_points, game.away_points = 10, 20
    game.save()
    new_hash = final_score_hash(game)
    assert new_hash is not None
    grade_game(game, new_hash)
    summary = ModelSeasonSummary.objects.get()
    assert (summary.graded, summary.su_correct) == (1, 0)


def test_rebuild_removes_rows_with_no_results() -> None:
    """A rebuild drops summary rows that no result backs any more."""
    result = GradeResultFactory.create()
    result_summaries.rebuild()
    assert ModelWeekSummary.objects.count() == 1
    result.delete()
    result_summaries.rebuild()
    assert not ModelWeekSummary.objects.exists()
    assert not ModelSeasonSummary.objects.exists()


def test_rebuild_can_be_limited_to_one_model() -> None:
    """Narrowing a rebuild leaves other models' rows alone."""
    a, b = GradeResultFactory.create_batch(2)
    result_summaries.rebuild()
    ModelWeekSummary.objects.filter(model=b.model).update(graded=99)
    result_summaries.rebuild(model_ids=[a.model_id])
    assert ModelWeekSummary.objects.get(model=b.model).graded == 99


def test_management_command_rebuilds() -> None:
    """The command rebuilds every summary and reports the count."""
    GradeResultFactory.create()
    call_command("rebuild_result_summaries")
    assert ModelSeasonSummary.objects.count() == 1
    call_command("rebuild_result_summaries", season=1900)
    assert ModelSeasonSummary.objects.count() == 1  # other seasons are untouched


def test_voiding_a_graded_pick_updates_the_summary() -> None:
    """A pick voided after grading leaves the graded counts and becomes excluded."""
    game = GameFactory.create(completed=True, home_points=30, away_points=20)
    pick = PickFactory.create(game=game)
    score_hash = final_score_hash(game)
    assert score_hash is not None
    grade_game(game, score_hash)
    assert ModelSeasonSummary.objects.get().graded == 1
    mark_result_voided(pick)
    summary = ModelSeasonSummary.objects.get()
    assert (summary.graded, summary.excluded) == (0, 1)


def _summary_queries(models: int) -> tuple[int, int]:
    """Return the queries to refresh a game, then rebuild, for ``models`` models."""
    game = GameFactory.create()
    for model in PredictiveModelFactory.create_batch(models):
        _result(model, game, su_correct=True)
    with CaptureQueriesContext(connection) as refresh:
        assert result_summaries.refresh_game(game) == models
    with CaptureQueriesContext(connection) as rebuild:
        result_summaries.rebuild(season=game.season_id)
    return len(refresh), len(rebuild)


def test_summary_queries_do_not_grow_with_models() -> None:
    """A refresh and a rebuild cost the same for one model or several (#888)."""
    assert _summary_queries(1) == _summary_queries(4)


def test_refresh_rewrites_the_rows_and_advances_updated_at() -> None:
    """An upsert onto a stored summary moves its ``updated_at`` on."""
    model = PredictiveModelFactory.create()
    game = GameFactory.create()
    _result(model, game, su_correct=True)
    result_summaries.refresh_game(game)
    before = timezone.now() - timedelta(days=1)
    ModelWeekSummary.objects.update(updated_at=before, graded=9)
    ModelSeasonSummary.objects.update(updated_at=before, graded=9)
    result_summaries.refresh_game(game)
    week = ModelWeekSummary.objects.get()
    season = ModelSeasonSummary.objects.get()
    assert (week.graded, season.graded) == (1, 1)
    assert week.updated_at > before
    assert season.updated_at > before
