"""Tests for backtesting an unsaved ranking recipe (#598)."""

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import GradedScore, Pick, PredictiveModel
from predictions.services import backtest
from predictions.services.backtest_runs import (
    BacktestRunError,
    RunStatus,
    get_run,
    start_draft_backtest,
)
from predictions.tests.test_backtest import SEASON, league, three_weeks
from rankings.models import RankingComponent, RankingConfig
from rankings.services.draft import DraftError, DraftRecipe, build_draft
from rankings.tests.support_results import GAME_LEVEL_KEYS, Fixture
from stats.models import Season, TeamGameStat, TeamSeasonStat

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

START = "predictions:draft-backtest-start"


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start each test with an empty cache (as-of rankings and runs are cached)."""
    cache.clear()


def _login(client: Client) -> int:
    """Sign ``client`` in as a new member and return their id."""
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return user.pk


def _recipe(weights: tuple[str, str] = ("1", "1")) -> DraftRecipe:
    """Return a recipe over the two game-level stats of the fixture league."""
    return DraftRecipe(
        options=(
            ("title", ""),
            ("season", str(SEASON)),
            ("cohort", "fbs"),
            ("normalization", "zscore"),
            ("missing_policy", "exclude"),
            ("visibility", "link_only"),
        ),
        stats=GAME_LEVEL_KEYS,
        weights=weights,
    )


def _league_with_games() -> Fixture:
    """Return the three-week league."""
    fixture = league()
    three_weeks(fixture)
    return fixture


def test_a_draft_is_scored_without_being_saved() -> None:
    """The draft config is unsaved and carries the posted rows."""
    _league_with_games()
    before = RankingConfig.objects.count()
    config = build_draft(_recipe())
    assert config._state.adding
    assert [c.key for c in config.draft_components or ()] == list(GAME_LEVEL_KEYS)
    assert RankingConfig.objects.count() == before
    assert config.config_hash


def test_different_drafts_never_share_a_hash() -> None:
    """Two recipes that differ only in weights get different cache keys."""
    _league_with_games()
    assert (
        build_draft(_recipe(("1", "1"))).config_hash
        != build_draft(_recipe(("1", "3"))).config_hash
    )


def test_a_bad_recipe_is_refused_before_it_takes_a_slot() -> None:
    """An empty stat list raises, and the run slot stays free."""
    _league_with_games()
    empty = DraftRecipe(_recipe().options, (), ())
    with pytest.raises(DraftError):
        build_draft(empty)
    with pytest.raises(BacktestRunError):
        start_draft_backtest(1, empty)
    start_draft_backtest(1, _recipe())


def test_a_draft_backtest_matches_the_same_saved_recipe() -> None:
    """The unsaved run reports exactly what the saved ranking would."""
    fixture = _league_with_games()
    run = start_draft_backtest(1, _recipe())
    stored = get_run(run.run_id)
    assert stored is not None
    assert stored.status is RunStatus.DONE
    assert len(stored.reports) == 1
    saved = backtest.run_backtest(fixture.config, SEASON, history=[])
    assert stored.reports[0].games == saved.games == 2
    assert stored.reports[0].brier == saved.brier
    assert stored.reports[0].label == "Backtest"


def test_a_draft_backtest_writes_nothing() -> None:
    """No ranking, pick, grade or model is created."""
    _league_with_games()
    rankings = RankingConfig.objects.count()
    components = RankingComponent.objects.count()
    start_draft_backtest(1, _recipe())
    assert RankingConfig.objects.count() == rankings
    assert RankingComponent.objects.count() == components
    assert not Pick.objects.exists()
    assert not GradedScore.objects.exists()
    assert not PredictiveModel.objects.exists()


def test_a_draft_backtest_has_no_lookahead() -> None:
    """Rewriting later games and season totals leaves earlier forecasts alone."""
    _league_with_games()
    before = backtest.collect_samples(build_draft(_recipe()), SEASON).samples[0]
    cache.clear()
    # Week 3 box scores and season-final stats are the future for week 2.
    TeamGameStat.objects.filter(game__week=3).update(value=-9_999.0)
    TeamSeasonStat.objects.update(value=10_000.0)
    after = backtest.collect_samples(build_draft(_recipe()), SEASON).samples[0]
    assert after.home_composite == pytest.approx(before.home_composite)
    assert after.away_composite == pytest.approx(before.away_composite)


def test_the_long_run_covers_the_newest_seasons() -> None:
    """Asking for three seasons tests each season that has games, newest first."""
    _league_with_games()
    run = start_draft_backtest(1, _recipe(), seasons=3)
    stored = get_run(run.run_id)
    assert stored is not None
    assert [r.season for r in stored.reports] == [SEASON]
    assert Season.objects.filter(year=SEASON).exists()


def test_the_member_sees_the_result_and_others_do_not(client: Client) -> None:
    """Starting from the builder form lands on a badged page only the starter reads."""
    _league_with_games()
    _login(client)
    response = client.post(
        reverse(START),
        {
            "title": "",
            "season": str(SEASON),
            "cohort": "fbs",
            "normalization": "zscore",
            "missing_policy": "exclude",
            "visibility": "link_only",
            "stat": list(GAME_LEVEL_KEYS),
            "weight": ["1", "1"],
            "seasons": "1",
        },
    )
    assert response.status_code == 302
    page = client.get(response["Location"])
    body = page.content.decode()
    assert page.status_code == 200
    assert "Historical backtest, not a forecast" in body
    assert "Straight up" in body
    other = Client()
    _login(other)
    assert other.get(response["Location"]).status_code == 404


def test_anonymous_cannot_start_or_read(client: Client) -> None:
    """Signed-out visitors are sent to sign in."""
    assert client.post(reverse(START), {}).status_code == 302
    assert (
        client.get(reverse("predictions:draft-backtest", args=["x"])).status_code == 302
    )


def test_a_bad_post_shows_the_problem(client: Client) -> None:
    """Htmx gets the message in the panel, not an error page."""
    _login(client)
    response = client.post(
        reverse(START),
        {"season": str(SEASON), "cohort": "fbs"},
        headers={"HX-Request-Type": "partial"},
    )
    assert response.status_code == 200
    assert 'role="alert"' in response.content.decode()
