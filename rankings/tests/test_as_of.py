"""Tests for rankings as of a past week: no lookahead, availability and caching."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from pytest_django import DjangoAssertNumQueries

from rankings.services.as_of import (
    build_as_of_matrix,
    compute_ranking_as_of,
    cutoff_for_week,
    game_level_keys,
    is_available,
    split_availability,
)
from rankings.tests.factories import RankingComponentFactory
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    SEASON,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.tests.factories import StatDefinitionFactory, SyncRunFactory

pytestmark = pytest.mark.django_db

WEEK_1 = {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0), "Charlie": (300.0, 2.0)}
WEEK_2 = {"Alpha": (100.0, 3.0), "Bravo": (400.0, 1.0), "Charlie": (600.0, 0.0)}


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


def _fixture() -> Fixture:
    """Return a ranking with box scores in weeks 1 and 2."""
    fixture = build_ranking(keys=GAME_LEVEL_KEYS)
    add_game(fixture, 1, week_start(1), WEEK_1)
    add_game(fixture, 2, week_start(2), WEEK_2)
    return fixture


def _order(fixture: Fixture, week: int) -> list[str]:
    """Return team names in rank order as of the start of ``week``."""
    cutoff = cutoff_for_week(SEASON, "regular", week)
    assert cutoff is not None
    result = compute_ranking_as_of(fixture.config, cutoff).result
    assert result is not None
    names = {ts.team_id: name for name, ts in fixture.teams.items() for ts in [ts]}
    return [names[score.team_id] for score in result.scores]


def test_cutoff_is_the_first_kickoff_of_the_week() -> None:
    """The cutoff is the earliest start in the week, and None for an empty week."""
    fixture = _fixture()
    add_game(fixture, 2, week_start(2) - timedelta(hours=5), {"Bravo": (1.0, 1.0)})
    assert cutoff_for_week(SEASON, "regular", 2) == week_start(2) - timedelta(hours=5)
    assert cutoff_for_week(SEASON, "regular", 9) is None


def test_week_two_uses_only_week_one_games() -> None:
    """As of week 2, week-1 box scores decide; week 3 sees both weeks."""
    fixture = _fixture()
    assert _order(fixture, 2) == ["Alpha", "Bravo", "Charlie"]
    add_game(fixture, 3, week_start(3), {"Alpha": (1.0, 1.0)})
    # With week 2 counted, Charlie's 900 yards and 0 turnovers lead.
    assert _order(fixture, 3)[0] == "Charlie"


def test_no_lookahead_game_after_cutoff_changes_nothing() -> None:
    """A game at or after the cutoff, or a changed box score, leaves week N untouched."""
    fixture = _fixture()
    cutoff = cutoff_for_week(SEASON, "regular", 2)
    assert cutoff is not None
    before = compute_ranking_as_of(fixture.config, cutoff, use_cache=False)
    # A game exactly at the cutoff, and one far later, with wild values.
    add_game(fixture, 2, cutoff, {"Charlie": (9_999.0, 0.0)})
    add_game(
        fixture, 8, week_start(8), {"Charlie": (9_999.0, 0.0), "Alpha": (0.0, 99.0)}
    )
    after = compute_ranking_as_of(fixture.config, cutoff, use_cache=False)
    assert after.result == before.result
    assert after.games_counted == before.games_counted == 3


def test_matrix_sums_games_and_counts_them() -> None:
    """A team's value is the sum of its games before the cutoff, and team.games counts."""
    fixture = _fixture()
    add_game(fixture, 1, week_start(1) + timedelta(hours=3), {"Alpha": (50.0, 1.0)})
    matrix, games = build_as_of_matrix(
        fixture.config, SEASON, ["team.total_yards"], week_start(2)
    )
    assert matrix[fixture.teams["Alpha"].team_id]["team.total_yards"] == 550.0
    assert games == 4


def test_derived_per_game_stat_uses_games_counted() -> None:
    """Yards per game divides the summed yards by the games counted."""
    fixture = _fixture()
    add_game(fixture, 1, week_start(1) + timedelta(hours=3), {"Alpha": (100.0, 0.0)})
    matrix, _ = build_as_of_matrix(
        fixture.config, SEASON, ["team.total_yards_per_game"], week_start(2)
    )
    assert matrix[fixture.teams["Alpha"].team_id]["team.total_yards_per_game"] == 300.0


def test_stats_without_a_game_source_are_unavailable() -> None:
    """Allowed-yards stats have no box-score source, so they are listed, not filled."""
    assert is_available("team.total_yards")
    assert is_available("team.total_yards_per_game")
    assert not is_available("team.total_yards_allowed")
    assert not is_available("team.total_yards_allowed_per_game")
    assert "team.total_yards" in game_level_keys()
    assert split_availability(["team.total_yards", "team.sacks_allowed_x"]) == (
        ["team.total_yards"],
        ["team.sacks_allowed_x"],
    )


def test_unavailable_component_is_left_out_of_the_score() -> None:
    """An unavailable stat is named, never filled from season values, and not scored."""
    fixture = _fixture()
    season_only = StatDefinitionFactory.create(
        key="team.season_only", label="Season only"
    )
    RankingComponentFactory.create(
        config=fixture.config, stat=season_only, weight=Decimal(5)
    )
    cutoff = cutoff_for_week(SEASON, "regular", 2)
    assert cutoff is not None
    computed = compute_ranking_as_of(fixture.config, cutoff, use_cache=False)
    assert computed.unavailable == ("team.season_only",)
    assert set(computed.available) == set(GAME_LEVEL_KEYS)
    assert computed.result is not None
    assert "team.season_only" not in computed.result.weights


def test_all_unavailable_gives_no_result() -> None:
    """With no usable stat there is nothing to rank."""
    fixture = build_ranking()  # pts_test / allowed_test have no game source
    add_game(fixture, 1, week_start(1), WEEK_1)
    computed = compute_ranking_as_of(fixture.config, week_start(2))
    assert computed.result is None
    assert len(computed.unavailable) == 2


def test_cached_per_config_week_and_data_version() -> None:
    """A repeat call hits the cache; another cutoff or a new sync run recomputes."""
    fixture = _fixture()
    cutoff = week_start(2)
    first = compute_ranking_as_of(fixture.config, cutoff)
    assert not first.from_cache
    assert compute_ranking_as_of(fixture.config, cutoff).from_cache
    assert not compute_ranking_as_of(fixture.config, week_start(3)).from_cache
    SyncRunFactory.create(season=SEASON)
    assert not compute_ranking_as_of(fixture.config, cutoff).from_cache


def test_availability_reads_the_stored_keys_once(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """Checking many stats costs the same one read as checking one."""
    keys = ["team.total_yards", "team.total_yards_per_game", "team.total_yards_allowed"]

    with django_assert_num_queries(1):
        split_availability(keys)
