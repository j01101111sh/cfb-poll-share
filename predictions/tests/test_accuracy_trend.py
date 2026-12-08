"""Tests for the cumulative accuracy trend and its chart on the model page (E10-02)."""

import pytest
from django.test import Client
from django.utils import timezone

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.services.accuracy_trend import SERIES_LABELS, build_accuracy_trend
from predictions.tests.factories import (
    ModelSeasonSummaryFactory,
    ModelWeekSummaryFactory,
    PredictiveModelFactory,
)
from stats.models import SeasonType
from stats.tests.factories import SeasonFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _week(model: object, season: object, week: int, **counts: int) -> None:
    """Create a regular-season week summary with the given counts."""
    ModelWeekSummaryFactory.create(model=model, season=season, week=week, **counts)


def test_points_are_running_totals_on_matched_subsets() -> None:
    """Each point sums the weeks so far; baselines use only games they called."""
    model = PredictiveModelFactory.create()
    season = SeasonFactory.create()
    _week(
        model, season, 1, graded=4, su_correct=3, vegas_games=2,
        vegas_baseline_correct=1, vegas_model_correct=2,
    )  # fmt: skip
    _week(
        model, season, 2, graded=6, su_correct=3, vegas_games=2,
        vegas_baseline_correct=2, vegas_model_correct=1, ap_games=4,
        ap_baseline_correct=3, ap_model_correct=2,
    )  # fmt: skip
    trend = build_accuracy_trend(model, str(season.pk))
    assert trend.labels == ("Wk 1", "Wk 2")
    by_label = trend.lines
    assert by_label["Model"] == (75.0, 60.0)
    assert by_label["Vegas favorite"] == (50.0, 75.0)
    # AP made no call in week 1, so its line starts as a gap.
    assert by_label["AP poll favorite"] == (None, 75.0)
    assert list(trend.lines) == list(SERIES_LABELS)
    assert len(trend.table.rows) == 2
    assert trend.chart["labels"] == ["Wk 1", "Wk 2"]  # the JSON the page embeds


def test_weeks_sort_regular_before_postseason_and_skip_empty_weeks() -> None:
    """Order is season, regular before postseason, then week; empty weeks drop."""
    model = PredictiveModelFactory.create()
    season = SeasonFactory.create()
    ModelWeekSummaryFactory.create(
        model=model, season=season, season_type=SeasonType.POSTSEASON, week=1,
        graded=1, su_correct=1,
    )  # fmt: skip
    _week(model, season, 14, graded=2, su_correct=1)
    _week(model, season, 15)  # nothing graded
    trend = build_accuracy_trend(model, str(season.pk))
    assert trend.labels == ("Wk 14", "Post 1")


def test_all_seasons_labels_carry_the_year() -> None:
    """With every season shown the labels name the season so weeks stay apart."""
    model = PredictiveModelFactory.create()
    first, second = SeasonFactory.create(year=2024), SeasonFactory.create(year=2025)
    _week(model, first, 1, graded=1, su_correct=1)
    _week(model, second, 1, graded=1, su_correct=0)
    all_seasons = build_accuracy_trend(model)
    assert all_seasons.labels == ("2024 Wk 1", "2025 Wk 1")
    one = build_accuracy_trend(model, "2025")
    assert one.labels == ("Wk 1",)


def test_other_models_weeks_are_ignored() -> None:
    """Only the model's own weeks feed its chart."""
    model = PredictiveModelFactory.create()
    _week(PredictiveModelFactory.create(), SeasonFactory.create(), 1, graded=3)
    assert build_accuracy_trend(model).weeks == 0


def _client(owner: User) -> Client:
    """Return a client signed in as ``owner``."""
    client = Client()
    client.login(username=owner.username, password=DEFAULT_PASSWORD)
    return client


def test_model_page_draws_chart_with_matching_table() -> None:
    """The page has the canvas, its JSON block, the table and the chart script."""
    owner = UserFactory.create()
    model = PredictiveModelFactory.create(owner=owner, first_locked_at=timezone.now())
    season = SeasonFactory.create()
    _week(model, season, 1, graded=2, su_correct=1)
    ModelSeasonSummaryFactory.create(model=model, season=season, graded=2, su_correct=1)
    html = _client(owner).get(f"/models/{model.slug}/").content.decode()
    assert 'data-chart="accuracy-trend-data"' in html
    assert 'id="accuracy-trend-data"' in html
    assert "Cumulative straight-up accuracy through each week" in html
    assert "chart" in html  # the Vite entry is loaded


def test_model_page_has_no_chart_before_anything_is_graded() -> None:
    """With nothing graded there is no chart or empty table."""
    owner = UserFactory.create()
    model = PredictiveModelFactory.create(owner=owner, first_locked_at=timezone.now())
    html = _client(owner).get(f"/models/{model.slug}/").content.decode()
    assert "accuracy-trend-data" not in html
