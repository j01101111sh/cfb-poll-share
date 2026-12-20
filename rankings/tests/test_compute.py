"""Tests for computing and caching rankings."""

import time
from datetime import datetime
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from rankings.models import Cohort, RankingConfig
from rankings.services.compute import (
    cache_key,
    compute_ranking,
    latest_sync_run_id,
    resolve_season,
)
from rankings.services.scoring import InvalidScoringInputError
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import (
    Classification,
    StatDefinition,
    SyncRun,
    TeamSeason,
    TeamSeasonStat,
)
from stats.tests.factories import (
    ConferenceFactory,
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    SyncRunFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

SEASON = 2026


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache."""
    cache.clear()


def _config(*, cohort: str = Cohort.FBS, **kwargs: object) -> RankingConfig:
    """Return a ranking for ``SEASON`` with its hash up to date."""
    season = SeasonFactory.create(year=SEASON)
    return RankingConfigFactory.create(season=season, cohort=cohort, **kwargs)


def _team(
    value: float, stat: StatDefinition, *, classification: str = Classification.FBS
) -> TeamSeason:
    """Create a team season in ``SEASON`` with one stat value; return it."""
    team_season = TeamSeasonFactory.create(
        season=SeasonFactory.create(year=SEASON), classification=classification
    )
    TeamSeasonStatFactory.create(
        team_season=team_season, stat_definition=stat, value=value
    )
    return team_season


def test_resolve_season_uses_current_when_blank(frozen_now: datetime) -> None:
    """A config with no season follows the current season."""
    config = RankingConfigFactory.create()
    assert resolve_season(config) == 2026


def test_computes_ranks_from_warehouse() -> None:
    """The best stat value ranks first."""
    stat = StatDefinitionFactory.create()
    config = _config()
    RankingComponentFactory.create(config=config, stat=stat, weight=Decimal(1))
    config.refresh_from_db()
    low, high = _team(1, stat), _team(9, stat)
    ranking = compute_ranking(config)
    assert [s.team_id for s in ranking.result.scores] == [
        high.team_id,
        low.team_id,
    ]
    assert ranking.from_cache is False


def test_second_call_is_served_from_cache() -> None:
    """A repeat call does no scoring queries."""
    stat = StatDefinitionFactory.create()
    config = _config()
    RankingComponentFactory.create(config=config, stat=stat)
    config.refresh_from_db()
    _team(1, stat)
    _team(2, stat)
    first = compute_ranking(config)
    with CaptureQueriesContext(connection) as queries:
        second = compute_ranking(config)
    assert second.from_cache is True
    assert second.result == first.result
    assert len(queries) == 1  # only the latest sync run lookup


def test_use_cache_false_recomputes() -> None:
    """Bypassing the cache always scores again."""
    stat = StatDefinitionFactory.create()
    config = _config()
    RankingComponentFactory.create(config=config, stat=stat)
    config.refresh_from_db()
    _team(1, stat)
    compute_ranking(config)
    assert compute_ranking(config, use_cache=False).from_cache is False


def test_new_sync_run_invalidates() -> None:
    """A new sync run for the season gives a fresh computation."""
    stat = StatDefinitionFactory.create()
    config = _config()
    RankingComponentFactory.create(config=config, stat=stat)
    config.refresh_from_db()
    team = _team(1, stat)
    other = _team(5, stat)
    SyncRunFactory.create(season=SEASON)
    before = compute_ranking(config)
    assert compute_ranking(config).from_cache is True
    TeamSeasonStat.objects.filter(team_season=team, stat_definition=stat).update(
        value=10
    )
    SyncRunFactory.create(season=SEASON)
    after = compute_ranking(config)
    assert after.from_cache is False
    assert after.sync_run_id != before.sync_run_id
    assert after.result.scores[0].team_id == team.team_id
    assert other.team_id != team.team_id


def test_sync_for_another_season_does_not_invalidate() -> None:
    """Only runs for the ranking's own season matter."""
    stat = StatDefinitionFactory.create()
    config = _config()
    RankingComponentFactory.create(config=config, stat=stat)
    config.refresh_from_db()
    _team(1, stat)
    compute_ranking(config)
    SyncRunFactory.create(season=SEASON - 1)
    assert compute_ranking(config).from_cache is True


def test_status_runs_do_not_invalidate() -> None:
    """Game status polling never changes season stats, so it keeps the cache."""
    stat = StatDefinitionFactory.create()
    config = _config()
    RankingComponentFactory.create(config=config, stat=stat)
    config.refresh_from_db()
    _team(1, stat)
    SyncRunFactory.create(season=SEASON)
    compute_ranking(config)
    SyncRunFactory.create(season=SEASON, kind=SyncRun.Kind.STATUS)
    assert compute_ranking(config).from_cache is True


def test_latest_sync_run_id_none_without_runs() -> None:
    """No runs gives None, and the key still builds."""
    assert latest_sync_run_id(SEASON) is None
    assert cache_key("abc", SEASON, None) == "ranking:v1:abc:2026:0"


def test_recipe_change_gives_new_hash_and_miss() -> None:
    """Changing a weight changes the config hash, so the cache misses."""
    stat, stat2 = StatDefinitionFactory.create(), StatDefinitionFactory.create()
    config = _config()
    RankingComponentFactory.create(config=config, stat=stat, weight=Decimal(1))
    comp2 = RankingComponentFactory.create(config=config, stat=stat2, weight=Decimal(1))
    config.refresh_from_db()
    team = _team(1, stat)
    TeamSeasonStatFactory.create(team_season=team, stat_definition=stat2, value=1)
    first = compute_ranking(config)
    comp2.weight = Decimal(3)
    comp2.save()
    config.refresh_from_db()
    second = compute_ranking(config)
    assert second.from_cache is False
    assert second.config_hash != first.config_hash


def test_title_change_keeps_cache() -> None:
    """Retitling does not change the hash, so the cache still hits."""
    stat = StatDefinitionFactory.create()
    config = _config()
    RankingComponentFactory.create(config=config, stat=stat)
    config.refresh_from_db()
    _team(1, stat)
    compute_ranking(config)
    config.title = "Renamed"
    config.save()
    assert compute_ranking(config).from_cache is True


def test_cohort_fbs_excludes_fcs_and_fbs_fcs_includes_it() -> None:
    """The cohort chooses which divisions are ranked."""
    stat = StatDefinitionFactory.create()
    fbs_config = _config()
    RankingComponentFactory.create(config=fbs_config, stat=stat)
    fbs_config.refresh_from_db()
    both = RankingConfigFactory.create(season_id=SEASON, cohort=Cohort.FBS_FCS)
    RankingComponentFactory.create(config=both, stat=stat)
    both.refresh_from_db()
    fbs, fcs = _team(1, stat), _team(2, stat, classification=Classification.FCS)
    assert {s.team_id for s in compute_ranking(fbs_config).result.scores} == {
        fbs.team_id
    }
    assert {s.team_id for s in compute_ranking(both).result.scores} == {
        fbs.team_id,
        fcs.team_id,
    }


def test_conference_cohort_filters() -> None:
    """A conference ranking only includes that conference."""
    stat = StatDefinitionFactory.create()
    conference = ConferenceFactory.create()
    config = RankingConfigFactory.create(
        season=SeasonFactory.create(year=SEASON),
        cohort=Cohort.CONFERENCE,
        conference=conference,
    )
    RankingComponentFactory.create(config=config, stat=stat)
    config.refresh_from_db()
    inside = _team(1, stat)
    TeamSeason.objects.filter(pk=inside.pk).update(conference=conference)
    _team(2, stat)
    scores = compute_ranking(config).result.scores
    assert [s.team_id for s in scores] == [inside.team_id]


def test_derived_stat_is_computed_from_inputs() -> None:
    """A derived stat ranks on its computed value."""
    yards = StatDefinitionFactory.create(key="team.total_yards")
    games = StatDefinitionFactory.create(key="team.games")
    per_game = StatDefinitionFactory.create(
        key="team.total_yards_per_game",
        is_derived=True,
        source_endpoint="",
        source_field="",
    )
    config = _config()
    RankingComponentFactory.create(config=config, stat=per_game)
    config.refresh_from_db()
    # Fewer total yards but far fewer games: the better per-game team.
    a = TeamSeasonFactory.create(season=SeasonFactory.create(year=SEASON))
    b = TeamSeasonFactory.create(season=SeasonFactory.create(year=SEASON))
    for ts, y, g in ((a, 1000, 10), (b, 900, 5)):
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=yards, value=y)
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=games, value=g)
    scores = compute_ranking(config).result.scores
    assert scores[0].team_id == b.team_id


def test_no_components_raises() -> None:
    """A recipe with no stats cannot be scored."""
    config = _config()
    with pytest.raises(InvalidScoringInputError):
        compute_ranking(config)


def test_empty_cohort_gives_empty_result() -> None:
    """A season with no data scores nobody."""
    stat = StatDefinitionFactory.create()
    config = _config()
    RankingComponentFactory.create(config=config, stat=stat)
    config.refresh_from_db()
    assert compute_ranking(config).result.scores == ()


def test_cold_fbs_computation_under_one_second() -> None:
    """A cold FBS ranking with 10 stats and a full season finishes in 1 s."""
    season = SeasonFactory.create(year=SEASON)
    stats = [StatDefinitionFactory.create() for _ in range(10)]
    config = RankingConfigFactory.create(season=season)
    for stat in stats:
        RankingComponentFactory.create(config=config, stat=stat, weight=Decimal(1))
    config.refresh_from_db()
    conference = ConferenceFactory.create()
    team_seasons = TeamSeason.objects.bulk_create(
        TeamSeason(
            team=TeamFactory.create(),
            season=season,
            conference=conference,
            classification=Classification.FBS,
        )
        for _ in range(134)
    )
    TeamSeasonStat.objects.bulk_create(
        TeamSeasonStat(
            team_season=ts, stat_definition=stat, value=float(i * 7 % 101 + n)
        )
        for i, ts in enumerate(team_seasons)
        for n, stat in enumerate(stats)
    )
    started = time.perf_counter()
    ranking = compute_ranking(config)
    elapsed = time.perf_counter() - started
    assert len(ranking.result.scores) == 134
    assert elapsed < 1.0


def test_points_per_game_comes_from_game_results() -> None:
    """A ranking on points per game works with no stored stats at all."""
    per_game = StatDefinitionFactory.create(
        key="team.points_per_game",
        is_derived=True,
        source_endpoint="",
        source_field="",
    )
    config = _config()
    RankingComponentFactory.create(config=config, stat=per_game)
    config.refresh_from_db()
    season = SeasonFactory.create(year=SEASON)
    low, high = (TeamSeasonFactory.create(season=season) for _ in range(2))
    GameFactory.create(
        season=season,
        home_team_season=high,
        away_team_season=low,
        home_points=45,
        away_points=3,
        completed=True,
    )
    scores = compute_ranking(config).result.scores
    assert [s.team_id for s in scores] == [high.team_id, low.team_id]
