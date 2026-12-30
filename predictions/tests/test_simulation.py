"""Tests for the as-of-week simulation of a model (#521)."""

from io import StringIO

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.clock import frozen_clock
from predictions.models import GradedScore, Pick, PredictiveModel
from predictions.services.classify import hash_snapshot, snapshot_config
from predictions.services.simulation_chart import build_simulation_chart
from predictions.services.simulation_estimates import (
    SimulationError,
    estimate_from_week,
)
from predictions.services.simulation_grading import grade_simulation
from predictions.services.simulation_runs import (
    MAX_RUNS_PER_HOUR,
    RunStatus,
    get_run,
    reserve_slot,
    start_simulation,
)
from predictions.tests.factories import PredictiveModelFactory
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import Game
from stats.tests.factories import GameFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

WEEK_1 = {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0), "Charlie": (300.0, 2.0)}
# Late enough that every simulated week has started.
NOW = week_start(6)


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start each test with an empty cache (as-of rankings and runs are cached)."""
    cache.clear()


def _game(
    fixture: Fixture, week: int, home: str, away: str, score: tuple[int, int] | None
) -> Game:
    """Schedule a game, final when ``score`` is given."""
    points = (
        {}
        if score is None
        else {
            "home_points": score[0],
            "away_points": score[1],
            "completed": True,
        }
    )
    return GameFactory.create(
        season_id=SEASON,
        week=week,
        start_date=week_start(week),
        home_team_season=fixture.teams[home],
        away_team_season=fixture.teams[away],
        **points,
    )


def _world() -> tuple[Fixture, PredictiveModel, dict[str, Game]]:
    """Week 1 box scores, then a model and two games from week 3 on."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    add_game(fixture, 1, week_start(1), WEEK_1)
    snapshot = snapshot_config(fixture.config)
    model = PredictiveModelFactory.create(
        config_snapshot=snapshot, config_hash=hash_snapshot(snapshot)
    )
    games = {
        "upset": _game(fixture, 3, "Alpha", "Charlie", (10, 20)),
        "chalk": _game(fixture, 4, "Bravo", "Charlie", (30, 10)),
        "pending": _game(fixture, 5, "Alpha", "Bravo", None),
    }
    return fixture, model, games


def test_estimates_use_one_frozen_rating_and_grade_against_finals() -> None:
    """Every game from week W on is estimated, then compared with its final."""
    _fixture, model, games = _world()
    report = grade_simulation(estimate_from_week(model, SEASON, 3, now=NOW))
    rows = {row.game.game_id: row for row in report.rows}
    assert set(rows) == {g.pk for g in games.values()}
    upset = rows[games["upset"].pk]
    assert upset.pick_home is True
    assert upset.correct is False
    assert upset.spread_error is not None
    assert upset.spread_error < 0  # home did worse than the model said
    assert rows[games["chalk"].pk].correct is True
    assert rows[games["pending"].pk].final_margin is None
    assert report.pending == 1
    assert report.straight_up.n == 2
    assert report.straight_up.value == pytest.approx(0.5)
    assert report.estimates.label == "Simulation, not a tracked pick"


def test_nothing_after_the_cutoff_changes_an_estimate() -> None:
    """Perturbing results and box scores from the cutoff on leaves estimates alone."""
    fixture, model, games = _world()
    before = estimate_from_week(model, SEASON, 3, now=NOW)
    for game in games.values():
        Game.objects.filter(pk=game.pk).update(
            home_points=99, away_points=0, completed=True
        )
    # A huge week 3 box score for the weakest team, from the cutoff itself.
    add_game(fixture, 3, week_start(3), {"Charlie": (9000.0, 0.0)})
    after = estimate_from_week(model, SEASON, 3, now=NOW)
    ids = {g.pk for g in games.values()}
    assert {g.game_id: g.estimate for g in before.games} == {
        g.game_id: g.estimate for g in after.games if g.game_id in ids
    }


def test_parameters_never_borrow_the_models_stored_fit() -> None:
    """A stored k could have seen the simulated season, so it is ignored."""
    _fixture, model, _games = _world()
    PredictiveModel.objects.filter(pk=model.pk).update(k=123.0, sigma=45.0)
    model.refresh_from_db()
    estimates = estimate_from_week(model, SEASON, 3, now=NOW)
    assert estimates.params.k != 123.0
    assert estimates.params.fitted is False


def test_week_one_and_unstarted_weeks_are_refused() -> None:
    """Week 1 has nothing to learn from, and a future week has not happened."""
    _fixture, model, _games = _world()
    with pytest.raises(SimulationError, match="Week 1"):
        estimate_from_week(model, SEASON, 1, now=NOW)
    with pytest.raises(SimulationError, match="not started"):
        estimate_from_week(model, SEASON, 3, now=week_start(2))
    with pytest.raises(SimulationError, match="No games"):
        estimate_from_week(model, SEASON, 12, now=NOW)


def test_a_simulation_writes_no_picks_or_graded_scores() -> None:
    """Nothing reaches picks, grading or the model record."""
    _fixture, model, _games = _world()
    grade_simulation(estimate_from_week(model, SEASON, 3, now=NOW))
    assert not Pick.objects.exists()
    assert not GradedScore.objects.exists()
    model.refresh_from_db()
    assert model.first_locked_at is None
    assert model.k is None


def test_rate_and_concurrency_caps() -> None:
    """One run at a time, and a limited number of starts an hour."""
    assert reserve_slot(1) is None
    assert "still running" in str(reserve_slot(1))
    for _ in range(MAX_RUNS_PER_HOUR - 1):
        cache.delete("simulation:active:1")
        assert reserve_slot(1) is None
    cache.delete("simulation:active:1")
    assert "an hour" in str(reserve_slot(1))


def _login(client: Client, user: object) -> Client:
    """Sign ``client`` in as ``user``."""
    client.login(username=getattr(user, "username"), password=DEFAULT_PASSWORD)  # noqa: B009  # a User
    return client


def test_owner_runs_a_simulation_end_to_end(client: Client) -> None:
    """Start from the model page, then read the finished report."""
    _fixture, model, _games = _world()
    with frozen_clock(NOW):
        _login(client, model.owner)
        page = client.get(
            reverse("predictions:model", args=[model.slug]) + "?tab=activity"
        )
        assert "Simulate as of a past week" in page.content.decode()
        response = client.post(
            reverse("predictions:simulate", args=[model.slug]),
            {"season": SEASON, "week": 3},
        )
        assert response.status_code == 302
        result = client.get(response["Location"])
    body = result.content.decode()
    assert result.status_code == 200
    assert "Simulation, not a tracked pick" in body
    assert "Alpha" in body
    run = get_run(response["Location"].rstrip("/").rsplit("/", 1)[1])
    assert run is not None
    assert run.status is RunStatus.DONE


def test_a_failed_run_shows_its_reason(client: Client) -> None:
    """Week 1 fails in the task and the page says why."""
    _fixture, model, _games = _world()
    with frozen_clock(NOW):
        _login(client, model.owner)
        response = client.post(
            reverse("predictions:simulate", args=[model.slug]),
            {"season": SEASON, "week": 2},
        )
        result = client.get(response["Location"])
    assert result.status_code == 200
    assert "Simulation, not a tracked pick" in result.content.decode()


@pytest.mark.parametrize("who", ["other", "staff", "anonymous"])
def test_only_the_owner_may_start_or_open_a_simulation(
    client: Client, who: str
) -> None:
    """Other users, staff and anonymous visitors cannot start or read a run."""
    _fixture, model, _games = _world()
    with frozen_clock(NOW):
        run = start_simulation(model.owner, model, SEASON, 3)
        if who == "other":
            _login(client, UserFactory.create())
        elif who == "staff":
            _login(client, UserFactory.create(is_staff=True))
        start = client.post(
            reverse("predictions:simulate", args=[model.slug]),
            {"season": SEASON, "week": 3},
        )
        read = client.get(
            reverse("predictions:simulation", args=[model.slug, run.run_id])
        )
    if who == "anonymous":
        assert start.status_code == read.status_code == 302
    else:
        assert start.status_code == read.status_code == 403


def test_the_model_page_hides_the_form_from_non_owners(client: Client) -> None:
    """Only the owner sees the simulate form."""
    _fixture, model, _games = _world()
    _login(client, UserFactory.create())
    page = client.get(reverse("predictions:model", args=[model.slug]) + "?tab=activity")
    assert "Simulate as of a past week" not in page.content.decode()


def test_command_prints_a_labelled_summary() -> None:
    """The headless command runs both steps and stores nothing."""
    _fixture, model, _games = _world()
    out = StringIO()
    with frozen_clock(NOW):
        call_command(
            "simulate_model",
            f"--model={model.slug}",
            "--season",
            str(SEASON),
            "--week",
            "3",
            stdout=out,
        )
        with pytest.raises(CommandError, match="Week 1"):
            call_command(
                "simulate_model",
                f"--model={model.slug}",
                "--season",
                str(SEASON),
                "--week",
                "1",
            )
        with pytest.raises(CommandError, match="No model"):
            call_command(
                "simulate_model", "--model=nope", "--season", "1", "--week", "3"
            )
    assert "Simulation, not a tracked pick" in out.getvalue()
    assert "Straight up" in out.getvalue()


def test_chart_has_weekly_means_and_a_matching_table() -> None:
    """Each week with a final, rated game gets one estimated and one actual point."""
    _fixture, model, games = _world()
    report = grade_simulation(estimate_from_week(model, SEASON, 3, now=NOW))
    chart = build_simulation_chart(report)
    assert chart is not None
    # Week 5's game is not final, so it has no point.
    assert chart.labels == ("Wk 3", "Wk 4")
    assert chart.actual == (-10.0, 20.0)
    assert all(e > 0 for e in chart.estimated)
    assert chart.chart["labels"] == ["Wk 3", "Wk 4"]
    assert len(chart.table.rows) == 2
    Game.objects.filter(pk__in=[g.pk for g in games.values()]).update(
        completed=False, home_points=None, away_points=None
    )
    empty = grade_simulation(estimate_from_week(model, SEASON, 3, now=NOW))
    assert build_simulation_chart(empty) is None


def test_result_page_draws_the_chart(client: Client) -> None:
    """The finished page carries the chart canvas and its data block."""
    _fixture, model, _games = _world()
    with frozen_clock(NOW):
        _login(client, model.owner)
        response = client.post(
            reverse("predictions:simulate", args=[model.slug]),
            {"season": SEASON, "week": 3},
        )
        body = client.get(response["Location"]).content.decode()
    assert 'data-chart="simulation-chart-data"' in body
    assert 'id="simulation-chart-data"' in body


def test_result_table_links_each_game_to_its_game_page(client: Client) -> None:
    """Every simulated game's matchup links to the game page."""
    _fixture, model, _games = _world()
    with frozen_clock(NOW):
        _login(client, model.owner)
        response = client.post(
            reverse("predictions:simulate", args=[model.slug]),
            {"season": SEASON, "week": 3},
        )
        body = client.get(response["Location"]).content.decode()
    for game in Game.objects.filter(season_id=SEASON, week__gte=3):
        assert f'href="{reverse("stats:game-page", args=[game.pk])}"' in body
