"""Tests for the leaderboard cache: hits, keys and invalidation on sync."""

import time

import pytest
from django.core.cache import cache
from django.test import Client
from pytest_django.fixtures import DjangoAssertNumQueries

from stats.models import StatDefinition, SyncRun, TeamSeasonStat
from stats.services.leaderboard import (
    LeaderboardFilters,
    LeaderboardQuery,
    QualifierFilter,
)
from stats.services.leaderboard_cache import (
    CACHE_KEY_VERSION,
    cached_leaderboard,
    data_version,
    invalidate_season,
    page_key,
)
from stats.signals import sync_completed
from stats.tests.factories import (
    SeasonFactory,
    StatDefinitionFactory,
    SyncRunFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2025


def _board() -> tuple[StatDefinition, LeaderboardQuery]:
    """Create two ranked teams and return the stat and a query for them."""
    stat = StatDefinitionFactory.create(key="team.test_stat", source_field="x")
    season = SeasonFactory.create(year=YEAR)
    for school, value in [("Alpha", 2.0), ("Bravo", 1.0)]:
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=stat, value=value)
    return stat, LeaderboardQuery(entity="team", season=YEAR, sort_key=stat.key)


def test_second_call_is_served_from_the_cache(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """A repeat of the same query runs no SQL."""
    _stat, query = _board()
    first = cached_leaderboard(query)
    with django_assert_num_queries(0):
        second = cached_leaderboard(query)
    assert [r.name for r in second.rows] == [r.name for r in first.rows]
    assert [r.name for r in second.rows] == ["Alpha", "Bravo"]


def test_key_depends_on_every_part_of_the_query() -> None:
    """Season, sort, filters, qualifier, direction and page each change the key."""
    base = LeaderboardQuery(entity="team", season=YEAR, sort_key="team.a")
    variants = [
        LeaderboardQuery(entity="team", season=YEAR - 1, sort_key="team.a"),
        LeaderboardQuery(entity="team", season=YEAR, sort_key="team.b"),
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key="team.a",
            filters=LeaderboardFilters(conference_id=1),
        ),
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key="team.a",
            qualifier=QualifierFilter(stat_key="team.games", minimum=5),
        ),
        LeaderboardQuery(
            entity="team", season=YEAR, sort_key="team.a", direction="ascending"
        ),
        LeaderboardQuery(entity="team", season=YEAR, sort_key="team.a", page=2),
        LeaderboardQuery(
            entity="team", season=YEAR, sort_key="team.a", stat_keys=("team.a",)
        ),
    ]
    keys = {page_key(q, "v") for q in [base, *variants]}
    assert len(keys) == len(variants) + 1
    assert page_key(base, "v") == page_key(base, "v")
    assert page_key(base, "v") != page_key(base, "w")


def test_sync_completed_invalidates_that_season_only() -> None:
    """A finished sync makes the season rebuild; other seasons keep their entries."""
    stat, query = _board()
    other_season = SeasonFactory.create(year=YEAR - 1)
    ts = TeamSeasonFactory.create(season=other_season, team=TeamFactory.create())
    TeamSeasonStatFactory.create(team_season=ts, stat_definition=stat, value=5.0)
    other = LeaderboardQuery(entity="team", season=YEAR - 1, sort_key=stat.key)
    cached_leaderboard(query)
    cached_leaderboard(other)
    before = data_version(YEAR), data_version(YEAR - 1)

    TeamSeasonStat.objects.filter(team_season__season_id=YEAR).update(value=0.5)
    # Still the old page: the change has not been announced.
    assert cached_leaderboard(query).rows[0].sort_value == 2.0

    run = SyncRunFactory.create(season=YEAR)
    sync_completed.send(sender=SyncRun, run=run, season=YEAR, weeks=[])
    assert data_version(YEAR) != before[0]
    assert data_version(YEAR - 1) == before[1]
    assert cached_leaderboard(query).rows[0].sort_value == 0.5
    assert cached_leaderboard(other).rows[0].sort_value == 5.0


def test_status_polling_leaves_the_cache_alone() -> None:
    """Game status runs never touch leaderboard stats, so they keep every page."""
    _stat, query = _board()
    cached_leaderboard(query)
    version = data_version(YEAR)
    run = SyncRunFactory.create(season=YEAR, kind=SyncRun.Kind.STATUS)
    sync_completed.send(sender=SyncRun, run=run, season=YEAR, weeks=[])
    assert data_version(YEAR) == version


def test_receiver_ignores_a_signal_without_a_run() -> None:
    """A malformed ``sync_completed`` does not raise or clear anything."""
    version = data_version(YEAR)
    sync_completed.send(sender=SyncRun, season=YEAR)
    assert data_version(YEAR) == version


def test_lost_version_gets_a_new_token_not_a_reused_one() -> None:
    """If the cache drops the version key, old pages can never match again."""
    _stat, query = _board()
    cached_leaderboard(query)
    old = data_version(YEAR)
    cache.delete(f"leaderboard:v{CACHE_KEY_VERSION}:version:{YEAR}")
    assert data_version(YEAR) != old


def test_invalidate_season_replaces_the_token() -> None:
    """Invalidating twice gives two different versions."""
    first = data_version(YEAR)
    invalidate_season(YEAR)
    second = data_version(YEAR)
    invalidate_season(YEAR)
    assert len({first, second, data_version(YEAR)}) == 3


def test_errors_are_not_cached() -> None:
    """A bad query raises every time."""
    _stat, _query = _board()
    bad = LeaderboardQuery(entity="team", season=YEAR, sort_key="team.nope")
    for _ in range(2):
        with pytest.raises(ValueError, match="Unknown stat"):
            cached_leaderboard(bad)


@pytest.mark.usefixtures("recorded_manifest")
def test_full_fbs_table_renders_within_the_budget(client: Client) -> None:
    """One fully synced season, an uncached FBS table: under 1 s of server time."""
    stats = [
        StatDefinitionFactory.create(key=f"team.bench_{i}", source_field=f"b{i}")
        for i in range(110)
    ]
    season = SeasonFactory.create(year=YEAR)
    for i in range(134):
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=f"School {i}")
        )
        TeamSeasonStat.objects.bulk_create(
            TeamSeasonStat(team_season=ts, stat_definition=d, value=float(i % 17))
            for d in stats
        )
    started = time.perf_counter()
    response = client.get("/leaderboards/", {"category": "offense"})
    elapsed = time.perf_counter() - started
    assert response.status_code == 200
    assert elapsed < 1.0, f"took {elapsed * 1000:.0f} ms"
