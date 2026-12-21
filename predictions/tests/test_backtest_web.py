"""Tests for running a historical backtest from the web (#500)."""

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import GradedScore, Pick, PredictiveModel
from predictions.services import backtest
from predictions.services.backtest_runs import (
    MAX_RUNS_PER_HOUR,
    BacktestRunError,
    RunStatus,
    get_run,
    reserve_slot,
    start_backtest,
)
from predictions.tests.test_backtest import SEASON, league, three_weeks
from rankings.models import Mode, RankingConfig
from rankings.tests.factories import RankingConfigFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start each test with an empty cache (as-of rankings and runs are cached)."""
    cache.clear()


def _login(client: Client, user: object) -> Client:
    """Sign ``client`` in as ``user``."""
    client.login(username=getattr(user, "username"), password=DEFAULT_PASSWORD)  # noqa: B009  # a User
    return client


def _ranking() -> RankingConfig:
    """Return a ranking with three finished weeks in ``SEASON``."""
    fixture = league()
    three_weeks(fixture)
    return fixture.config


def test_owner_runs_a_backtest_end_to_end(client: Client) -> None:
    """Start from the ranking page, then read the badged report."""
    config = _ranking()
    _login(client, config.owner)
    page = client.get(reverse("rankings:detail", args=[config.slug]) + "?tab=tools")
    assert "Backtest on a past season" in page.content.decode()
    response = client.post(
        reverse("predictions:backtest-start", args=[config.slug]), {"season": SEASON}
    )
    assert response.status_code == 302
    result = client.get(response["Location"])
    body = result.content.decode()
    assert result.status_code == 200
    assert "Historical backtest, not on the leaderboard" in body
    run = get_run(response["Location"].rstrip("/").rsplit("/", 1)[1])
    assert run is not None
    assert run.status is RunStatus.DONE
    assert run.report is not None
    # The web run is the very report the command line makes.
    direct = backtest.run_backtest(config, SEASON)
    assert run.report.games == direct.games == 2
    assert run.report.brier == direct.brier


def test_a_backtest_writes_no_picks_models_or_scores() -> None:
    """Nothing reaches picks, grading or the predictive leaderboard."""
    config = _ranking()
    start_backtest(config.owner, config, SEASON)
    assert not Pick.objects.exists()
    assert not GradedScore.objects.exists()
    assert not PredictiveModel.objects.exists()


def test_a_season_without_games_is_refused() -> None:
    """An empty season fails fast with a message and takes no slot."""
    config = _ranking()
    with pytest.raises(BacktestRunError, match="no finished games"):
        start_backtest(config.owner, config, SEASON - 10)
    assert reserve_slot(config.owner_id or 0) is None


def test_a_manual_ranking_cannot_be_backtested() -> None:
    """A hand-ordered ranking has no formula to replay."""
    config = RankingConfigFactory.create(mode=Mode.MANUAL, week=1)
    with pytest.raises(BacktestRunError, match="hand-ordered"):
        start_backtest(config.owner, config, SEASON)


def test_rate_and_concurrency_caps() -> None:
    """One run at a time, and a limited number of starts an hour."""
    assert reserve_slot(1) is None
    assert "still running" in str(reserve_slot(1))
    for _ in range(MAX_RUNS_PER_HOUR - 1):
        cache.delete("backtest:active:1")
        assert reserve_slot(1) is None
    cache.delete("backtest:active:1")
    assert "an hour" in str(reserve_slot(1))


def test_caps_do_not_share_the_simulation_slot() -> None:
    """A running simulation does not block a backtest."""
    cache.add("simulation:active:1", True, 60)
    assert reserve_slot(1) is None


def test_the_cap_shows_as_a_message_on_the_ranking_page(client: Client) -> None:
    """Hitting the cap sends the owner back with the reason."""
    config = _ranking()
    _login(client, config.owner)
    cache.add(f"backtest:active:{config.owner_id}", True, 60)
    response = client.post(
        reverse("predictions:backtest-start", args=[config.slug]),
        {"season": SEASON},
        follow=True,
    )
    assert "still running" in response.content.decode()


@pytest.mark.parametrize("who", ["other", "staff", "anonymous"])
def test_only_the_owner_may_start_or_open_a_backtest(client: Client, who: str) -> None:
    """Other users, staff and anonymous visitors cannot start or read a run."""
    config = _ranking()
    run = start_backtest(config.owner, config, SEASON)
    if who == "other":
        _login(client, UserFactory.create())
    elif who == "staff":
        _login(client, UserFactory.create(is_staff=True))
    start = client.post(
        reverse("predictions:backtest-start", args=[config.slug]), {"season": SEASON}
    )
    read = client.get(reverse("predictions:backtest", args=[config.slug, run.run_id]))
    if who == "anonymous":
        assert start.status_code == read.status_code == 302
    else:
        assert start.status_code == read.status_code == 403


def test_the_form_is_hidden_from_non_owners(client: Client) -> None:
    """Only the owner sees the backtest form."""
    config = _ranking()
    _login(client, UserFactory.create())
    page = client.get(reverse("rankings:detail", args=[config.slug]) + "?tab=tools")
    assert "Backtest on a past season" not in page.content.decode()


def test_an_unknown_run_is_a_404(client: Client) -> None:
    """An expired or invented run id is not found."""
    config = _ranking()
    _login(client, config.owner)
    response = client.get(reverse("predictions:backtest", args=[config.slug, "nope"]))
    assert response.status_code == 404
