"""Tests for historical calibration backtests (E9-06)."""

from datetime import UTC, datetime, timedelta
from io import StringIO

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError

from predictions.services import backtest
from rankings.models import RankingConfig
from rankings.tests.support_results import GAME_LEVEL_KEYS, Fixture, build_ranking
from stats.models import StatDefinition, TeamGameStat, TeamSeasonStat
from stats.tests.factories import (
    GameFactory,
    TeamGameStatFactory,
)

pytestmark = pytest.mark.django_db

SEASON = 2031


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start each test with an empty cache, since as-of rankings are cached."""
    cache.clear()


def kickoff(week: int) -> datetime:
    """Return a kickoff for ``week``, one week apart."""
    return datetime(2031, 8, 30, 19, 30, tzinfo=UTC) + timedelta(weeks=week - 1)


def play(
    fixture: Fixture,
    week: int,
    home: str,
    away: str,
    points: tuple[int, int],
    box: tuple[tuple[float, float], tuple[float, float]] = ((0, 0), (0, 0)),
    *,
    neutral: bool = False,
) -> None:
    """Play a finished game with scores and one box score row per stat per team."""
    game = GameFactory.create(
        season_id=SEASON,
        week=week,
        start_date=kickoff(week),
        home_team_season=fixture.teams[home],
        away_team_season=fixture.teams[away],
        home_points=points[0],
        away_points=points[1],
        completed=True,
        neutral_site=neutral,
    )
    for name, values in ((home, box[0]), (away, box[1])):
        for stat, value in zip((fixture.points, fixture.allowed), values, strict=True):
            TeamGameStatFactory.create(
                game=game,
                team_season=fixture.teams[name],
                stat_definition=stat,
                value=value,
            )


def league() -> Fixture:
    """Return a three-team ranking with game-level stats, ready for games."""
    return build_ranking(keys=GAME_LEVEL_KEYS)


def ranking_option(fixture: Fixture) -> str:
    """Return ``--ranking=<slug>`` as one argument.

    Slugs are URL-safe base64 and can start with ``-``; passed as a separate
    argument, argparse would read that as a flag (about 1 run in 64).
    """
    return f"--ranking={fixture.config.slug}"


STRONG = (500.0, 0.0)
MID = (400.0, 1.0)
WEAK = (300.0, 2.0)


def three_weeks(fixture: Fixture) -> None:
    """Weeks 1 to 3: Alpha beats Bravo beats Charlie, so weeks 2 and 3 can rank."""
    play(fixture, 1, "Alpha", "Charlie", (40, 10), (STRONG, WEAK))
    play(fixture, 1, "Bravo", "Charlie", (30, 20), (MID, WEAK))
    play(fixture, 2, "Alpha", "Bravo", (35, 14), (STRONG, MID))
    play(fixture, 3, "Bravo", "Charlie", (30, 20), (MID, WEAK))


def test_week_one_games_are_skipped_and_later_weeks_forecast() -> None:
    """With no box scores before week 1, only weeks 2 and later give samples."""
    fixture = league()
    three_weeks(fixture)
    result = backtest.collect_samples(fixture.config, SEASON)
    assert len(result.samples) == 2
    assert result.skipped == 2
    assert all(s.home_composite > s.away_composite for s in result.samples)


def test_samples_use_only_games_before_the_week() -> None:
    """Changing later weeks, or season totals, leaves earlier forecasts alone."""
    fixture = league()
    three_weeks(fixture)
    before = backtest.collect_samples(fixture.config, SEASON).samples[0]
    cache.clear()
    # Rewrite the future (week 3 box scores) and the season-final stats.
    TeamGameStat.objects.filter(game__week=3).update(value=-9_999.0)
    TeamSeasonStat.objects.update(value=10_000.0)
    after = backtest.collect_samples(fixture.config, SEASON).samples[0]
    assert after.home_composite == pytest.approx(before.home_composite)
    assert after.away_composite == pytest.approx(before.away_composite)


def test_fit_ignores_the_target_season_and_later() -> None:
    """History at or after the target season never reaches the fit."""
    fixture = league()
    three_weeks(fixture)
    params, games = backtest.fit_history(fixture.config, SEASON, [SEASON, SEASON + 1])
    assert games == 0
    assert not params.fitted


def test_report_is_labelled_and_scores_forecasts() -> None:
    """A report carries the Backtest label and the four metrics."""
    fixture = league()
    three_weeks(fixture)
    report = backtest.run_backtest(fixture.config, SEASON, history=[])
    assert report.label == "Backtest"
    assert report.games == 2
    assert report.straight_up.value == 1.0
    assert report.brier.value is not None
    assert report.brier.value < 0.25
    assert report.log_loss.value is not None
    assert report.margin_mae.n == 2
    assert not report.params.fitted
    assert report.training_games == 0


def test_backtest_writes_nothing() -> None:
    """A backtest stores no rows, so it cannot reach forward results."""
    fixture = league()
    three_weeks(fixture)
    configs = RankingConfig.objects.count()
    backtest.run_backtest(fixture.config, SEASON, history=[])
    assert RankingConfig.objects.count() == configs


def test_unavailable_stats_are_reported() -> None:
    """A stat with no box-score source is listed, not filled from season data."""
    fixture = build_ranking()
    StatDefinition.objects.filter(pk=fixture.points.pk).update(key="team.pts_test")
    play(fixture, 1, "Alpha", "Charlie", (40, 10))
    play(fixture, 2, "Alpha", "Bravo", (35, 14))
    result = backtest.collect_samples(fixture.config, SEASON)
    assert not result.samples
    assert result.skipped == 2


def test_history_is_fitted_from_earlier_seasons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Earlier-season games fit k and sigma; the target season may be empty."""
    fixture = league()
    three_weeks(fixture)
    real_fit = backtest.fit_parameters
    # The real fit wants 200 games; two are enough to show the wiring.
    monkeypatch.setattr(
        backtest,
        "fit_parameters",
        lambda samples, **kw: real_fit(samples, min_games=2, **kw),
    )
    report = backtest.run_backtest(fixture.config, SEASON + 1, history=[SEASON])
    assert report.params.fitted
    assert report.training_games == 2
    assert report.training_seasons == (SEASON,)
    assert report.games == 0
    assert report.brier.value is None


def test_loaded_seasons_before_lists_only_seasons_with_finished_games() -> None:
    """Seasons with no finished games are not offered as history."""
    fixture = league()
    three_weeks(fixture)
    assert backtest.loaded_seasons_before(SEASON + 1) == [SEASON]
    assert backtest.loaded_seasons_before(SEASON) == []
    assert backtest.has_games(SEASON)
    assert not backtest.has_games(SEASON - 1)


def test_command_prints_a_labelled_report() -> None:
    """The command writes the label and the metrics."""
    fixture = league()
    three_weeks(fixture)
    out = StringIO()
    call_command(
        "backtest_model",
        ranking_option(fixture),
        season=SEASON,
        history="2020-2021",
        stdout=out,
    )
    text = out.getvalue()
    assert "Backtest: season 2031" in text
    assert "Brier score" in text
    assert "Not loaded: 2020,2021" in text
    assert "CFBD calls" in text


def test_command_rejects_unknown_ranking_and_empty_season() -> None:
    """A bad slug or a season with no games is an error, not a silent no-op."""
    fixture = league()
    with pytest.raises(CommandError, match="No ranking"):
        call_command("backtest_model", ranking="nope", season=SEASON)
    with pytest.raises(CommandError, match="no finished games"):
        call_command(
            "backtest_model",
            ranking_option(fixture),
            season=SEASON,
            stdout=StringIO(),
        )


def test_command_accepts_a_slug_that_starts_with_a_dash() -> None:
    """Slugs can start with ``-``; the ``--ranking=<slug>`` form still parses."""
    fixture = league()
    three_weeks(fixture)
    RankingConfig.objects.filter(pk=fixture.config.pk).update(slug="-dashslug_01")
    out = StringIO()
    call_command(
        "backtest_model",
        "--ranking=-dashslug_01",
        season=SEASON,
        history="",
        stdout=out,
    )
    assert "Backtest: season 2031" in out.getvalue()
