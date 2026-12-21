"""Tests for the post-sync data quality checks and their dashboard panel."""

import logging
import math
from collections.abc import Iterator

import pytest

from stats.models import DataQualityFinding, SyncRun
from stats.services import data_quality
from stats.services.data_quality import run_quality_checks
from stats.services.quality_panel import build_quality_panel
from stats.services.stat_definition_specs import load_specs
from stats.services.stat_ranges import KEY_RANGES, out_of_range
from stats.services.sync_orchestrator import run_sync
from stats.services.sync_registry import SyncRegistry, SyncResult
from stats.tests.factories import (
    GameFactory,
    PlayerSeasonStatFactory,
    SeasonFactory,
    StatDefinitionFactory,
    SyncRunFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)
from stats.tests.test_sync_framework import _factory

pytestmark = pytest.mark.django_db

Check = DataQualityFinding.Check


def _subjects(run: SyncRun, kind: str) -> list[str]:
    """Return the stored subjects of one check for ``run``."""
    return list(
        DataQualityFinding.objects.filter(sync_run=run, kind=kind).values_list(
            "subject", flat=True
        )
    )


def test_clean_data_has_no_findings() -> None:
    """A scored, unique game and in-range stats produce nothing."""
    game = GameFactory.create(completed=True, home_points=30, away_points=20)
    TeamSeasonStatFactory.create(team_season=game.home_team_season, value=4000)
    run = SyncRunFactory.create(season=game.season.year)
    summary = run_quality_checks(run)
    assert set(summary.values()) == {0}
    assert run.quality_checked_at is not None
    assert not DataQualityFinding.objects.filter(sync_run=run).exists()


def test_completed_game_without_a_score_is_flagged() -> None:
    """Missing either score on a completed game is a finding; unplayed games are not."""
    season = SeasonFactory.create(year=2025)
    bad = GameFactory.create(season=season, completed=True, home_points=3)
    GameFactory.create(season=season, completed=False)
    GameFactory.create(season=season, completed=True, home_points=0, away_points=0)
    run = SyncRunFactory.create(season=2025)
    summary = run_quality_checks(run)
    assert summary[Check.COMPLETED_WITHOUT_SCORE] == 1
    assert _subjects(run, Check.COMPLETED_WITHOUT_SCORE) == [f"Game {bad.cfbd_id}"]


def test_duplicate_games_match_either_home_away_order() -> None:
    """Two ids for the same pairing in a week are flagged, even with sides swapped."""
    season = SeasonFactory.create(year=2025)
    first = GameFactory.create(season=season, week=4)
    GameFactory.create(
        season=season,
        week=4,
        home_team_season=first.away_team_season,
        away_team_season=first.home_team_season,
    )
    # Same pairing in another week is a rematch, not a duplicate.
    GameFactory.create(
        season=season,
        week=5,
        home_team_season=first.home_team_season,
        away_team_season=first.away_team_season,
    )
    run = SyncRunFactory.create(season=2025)
    assert run_quality_checks(run)[Check.DUPLICATE_GAME] == 1
    assert (
        "week 4"
        in DataQualityFinding.objects.filter(sync_run=run)
        .get(kind=Check.DUPLICATE_GAME)
        .message
    )


def test_team_without_any_team_season_is_flagged() -> None:
    """An orphan team is flagged; one with a season is not."""
    TeamSeasonFactory.create()
    orphan = TeamFactory.create()
    run = SyncRunFactory.create()
    assert run_quality_checks(run)[Check.TEAM_WITHOUT_SEASON] == 1
    assert _subjects(run, Check.TEAM_WITHOUT_SEASON) == [f"Team {orphan.cfbd_id}"]


def test_stat_values_outside_the_unit_range_are_flagged() -> None:
    """Team and player values that break their unit's range are found."""
    season = SeasonFactory.create(year=2025)
    percent = StatDefinitionFactory.create(unit="percent")
    team_season = TeamSeasonFactory.create(season=season)
    TeamSeasonStatFactory.create(
        team_season=team_season, stat_definition=percent, value=140
    )
    bad_player = PlayerSeasonStatFactory.create(
        player_season__team_season=TeamSeasonFactory.create(season=season),
        value=-3,
    )
    PlayerSeasonStatFactory.create(
        player_season__team_season=TeamSeasonFactory.create(season=season), value=10
    )
    # A different season is not this run's business.
    TeamSeasonStatFactory.create(
        team_season__season=SeasonFactory.create(year=2024),
        stat_definition=percent,
        value=500,
    )
    run = SyncRunFactory.create(season=2025)
    assert run_quality_checks(run)[Check.STAT_OUT_OF_RANGE] == 2
    subjects = _subjects(run, Check.STAT_OUT_OF_RANGE)
    assert any(subject.startswith(percent.key) for subject in subjects)
    assert any(bad_player.stat_definition.key in subject for subject in subjects)


@pytest.mark.parametrize(
    ("unit", "value", "bad"),
    [
        ("percent", 100, False),
        ("percent", 100.5, True),
        ("fraction", 0.5, False),
        ("fraction", 50, True),
        ("count", -1, True),
        ("yards", -20, False),
        ("ppa", 6, True),
        ("count", math.nan, True),
        ("yards", math.inf, True),
    ],
)
def test_out_of_range_by_unit(unit: str, value: float, bad: bool) -> None:
    """Each unit has bounds and non-finite numbers always fail."""
    assert out_of_range(unit, value) is bad


def test_rerun_replaces_findings_and_stores_at_most_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stored rows are capped but the summary counts all; a rerun does not double."""
    monkeypatch.setattr(data_quality, "MAX_STORED_PER_CHECK", 2)
    season = SeasonFactory.create(year=2025)
    for _ in range(3):
        GameFactory.create(season=season, completed=True)
    run = SyncRunFactory.create(season=2025)
    run_quality_checks(run)
    summary = run_quality_checks(run)
    assert summary[Check.COMPLETED_WITHOUT_SCORE] == 3
    assert DataQualityFinding.objects.filter(sync_run=run).count() == 2


def test_findings_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    """A finding is logged as a warning that names the check and a sample."""
    season = SeasonFactory.create(year=2025)
    game = GameFactory.create(season=season, completed=True)
    with caplog.at_level(logging.WARNING, logger="stats.services.data_quality"):
        run_quality_checks(SyncRunFactory.create(season=2025))
    assert any(
        "completed_without_score" in record.getMessage()
        and f"Game {game.cfbd_id}" in record.getMessage()
        for record in caplog.records
    )


def test_a_broken_check_is_recorded_and_the_others_still_run() -> None:
    """A check that raises counts as -1 and does not stop the rest."""

    def boom(season: int) -> Iterator[tuple[str, str]]:
        """Fail on purpose."""
        raise RuntimeError("boom")
        yield ("x", "y")  # pragma: no cover

    def one(season: int) -> Iterator[tuple[str, str]]:
        """Report one finding."""
        yield ("Game 1", "bad")

    run = SyncRunFactory.create()
    summary = run_quality_checks(
        run, {Check.DUPLICATE_GAME: boom, Check.COMPLETED_WITHOUT_SCORE: one}
    )
    assert summary == {Check.DUPLICATE_GAME: -1, Check.COMPLETED_WITHOUT_SCORE: 1}


def test_orchestrator_runs_checks_and_findings_do_not_fail_the_sync() -> None:
    """After a sync the checks run; flagged data leaves the run succeeded."""
    season = SeasonFactory.create(year=2026)
    GameFactory.create(season=season, completed=True)
    reg = SyncRegistry()
    reg.register("teams", lambda context: SyncResult())
    run = run_sync(SyncRun.Kind.FULL, 2026, sync_registry=reg, client_factory=_factory)
    assert run.status == SyncRun.Status.SUCCEEDED
    run.refresh_from_db()
    assert run.quality_summary[Check.COMPLETED_WITHOUT_SCORE] == 1
    assert DataQualityFinding.objects.filter(sync_run=run).count() == 1


def test_checks_also_run_after_a_failed_sync() -> None:
    """A failed run still gets its stored data checked."""
    season = SeasonFactory.create(year=2026)
    GameFactory.create(season=season, completed=True)

    def fail(context: object) -> SyncResult:
        """Fail the resource."""
        raise RuntimeError("down")

    reg = SyncRegistry()
    reg.register("teams", fail)
    run = run_sync(SyncRun.Kind.FULL, 2026, sync_registry=reg, client_factory=_factory)
    assert run.status == SyncRun.Status.FAILED
    run.refresh_from_db()
    assert run.quality_checked_at is not None


def test_orchestrator_survives_a_crash_in_the_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the checking step itself raises, the run's status is untouched."""

    def explode(run: SyncRun) -> dict[str, int]:
        """Fail on purpose."""
        raise RuntimeError("boom")

    monkeypatch.setattr("stats.services.sync_orchestrator.run_quality_checks", explode)
    reg = SyncRegistry()
    reg.register("teams", lambda context: SyncResult())
    run = run_sync(SyncRun.Kind.FULL, 2026, sync_registry=reg, client_factory=_factory)
    assert run.status == SyncRun.Status.SUCCEEDED


def test_panel_uses_the_latest_checked_run() -> None:
    """The panel reads the newest run the checks covered, clean or not."""
    assert build_quality_panel().run is None
    SyncRunFactory.create(season=2025)  # never checked
    season = SeasonFactory.create(year=2025)
    GameFactory.create(season=season, completed=True)
    run = SyncRunFactory.create(season=2025)
    run_quality_checks(run)
    panel = build_quality_panel()
    assert panel.run == run
    assert panel.total == 1
    assert not panel.clean
    assert len(panel.findings) == 1


@pytest.mark.parametrize(
    ("key", "value", "bad"),
    [
        ("team.off_total_ppa", 184.792, False),
        ("team.def_total_ppa", -38.6343, False),
        ("team.off_total_ppa", 6_000, True),
        ("team.off_ppa", 184.792, True),
    ],
)
def test_season_total_ppa_uses_its_own_range(key: str, value: float, bad: bool) -> None:
    """Summed PPA keys allow season-sized values while per-play PPA stays tight."""
    assert out_of_range("ppa", value, key) is bad


@pytest.mark.parametrize(
    ("value", "bad"), [(-5.4, False), (34.2, False), (-250.0, True), (250.0, True)]
)
def test_sp_rating_may_be_negative(value: float, bad: bool) -> None:
    """SP+ is below zero for below-average teams, so its range spans zero."""
    assert out_of_range("points", value, "team.sp_rating") is bad
    assert out_of_range("points", -5.4) is True


@pytest.mark.parametrize(
    ("key", "value", "bad"),
    [
        ("team.off_points_per_opportunity", 4.6, False),
        ("team.def_points_per_opportunity", 8.5, True),
        ("player.kicking_points", 157, False),
        ("player.kicking_points", 250, True),
        ("team.kicking_points", 190, False),
        ("team.kicking_points", 300, True),
        ("team.off_line_yards", 2.9, False),
        ("team.off_line_yards", 290, True),
        ("player.yards_per_punt", 44.1, False),
        ("player.yards_per_punt", 4410, True),
        ("player.rushing_yards_per_carry", -2.0, False),
        ("player.rushing_yards_per_carry", 600, True),
        ("player.rushing_long", 99, False),
        ("player.rushing_long", 180, True),
        ("player.field_goal_long", 62, False),
        ("player.punt_return_long", -3, False),
        ("player.punt_return_long", -60, True),
        ("player.punting_long", -1, True),
    ],
)
def test_tightened_key_ranges(key: str, value: float, bad: bool) -> None:
    """Per-stat ranges catch slips that the wide unit range lets through."""
    unit = {spec.key: spec.unit for spec in load_specs()}[key]
    assert out_of_range(unit, value, key) is bad


@pytest.mark.parametrize(
    ("unit", "value", "bad"),
    [
        ("count", 1_200, False),
        ("count", 50_000, True),
        ("seconds", 55_000, False),
        ("seconds", 90_000, True),
    ],
)
def test_count_and_seconds_unit_ranges(unit: str, value: float, bad: bool) -> None:
    """Season counts and possession time stay below the tightened ceilings."""
    assert out_of_range(unit, value) is bad


@pytest.mark.parametrize(
    ("key", "value", "bad"),
    [
        ("player.passing_yards", 4_500, False),
        ("player.passing_yards", 45_000, True),
        ("player.rushing_yards", -12, False),
        ("player.passing_tds", 48, False),
        ("player.passing_tds", 480, True),
        ("player.tackles", 150, False),
        ("player.tackles", 1_200, True),
        ("player.field_goals_made", 28, False),
        ("player.field_goals_made", 280, True),
        ("player.fumbles_lost", 9, False),
        ("player.fumbles_lost", 90, True),
        ("team.games", 15, False),
        ("team.games", 45, True),
        ("team.off_plays", 1_050, False),
        ("team.off_plays", 3_100, True),
        ("team.possession_time", 33_000, False),
        ("team.possession_time", 66_000, True),
        ("team.off_ppa", 0.31, False),
        ("team.def_passing_ppa", 3.1, True),
        ("team.off_explosiveness", 1.3, False),
        ("team.off_explosiveness", -0.2, True),
        ("team.off_avg_predicted_points", 2.4, False),
        ("team.off_avg_field_position", 68.0, False),
        ("team.off_avg_field_position", 29.0, True),
        ("team.def_line_yards", 2.9, False),
        ("team.def_line_yards", 7.5, True),
        ("player.field_goal_long", 77, True),
        ("team.off_avg_field_position", 45, False),
        ("team.off_avg_field_position", 90, False),
        ("team.def_avg_field_position", 91, True),
        ("team.off_open_field_yards", 1.6, False),
        ("team.off_open_field_yards", 16, True),
        ("team.def_second_level_yards", 1.0, False),
        ("team.def_second_level_yards", 6.5, True),
    ],
)
def test_grouped_key_ranges(key: str, value: float, bad: bool) -> None:
    """Family ranges flag duplicated or mixed-up values and accept real seasons."""
    unit = {spec.key: spec.unit for spec in load_specs()}[key]
    assert out_of_range(unit, value, key) is bad


def test_every_stored_count_yard_and_ppa_stat_has_a_key_range() -> None:
    """A stored stat left on its unit default would pass a duplicated value."""
    unbounded = [
        spec.key
        for spec in load_specs()
        if not spec.is_derived
        and spec.unit in {"count", "yards", "ppa", "seconds"}
        and spec.key not in KEY_RANGES
    ]
    assert unbounded == []


def test_every_key_range_names_a_stat_definition() -> None:
    """A range keyed by a misspelled or removed stat would never apply."""
    keys = {spec.key for spec in load_specs()}
    assert set(KEY_RANGES) <= keys
