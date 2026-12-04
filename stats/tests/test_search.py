"""Tests for the trigram search service."""

import pytest
from pytest_django.fixtures import DjangoAssertNumQueries

from stats.services.search import (
    MAX_QUERY_LENGTH,
    normalize_query,
    search,
    search_players,
    search_teams,
)
from stats.tests.factories import (
    PlayerFactory,
    PlayerSeasonFactory,
    SeasonFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db


def test_normalize_query_trims_collapses_and_caps() -> None:
    """Whitespace is collapsed and absurdly long input is cut."""
    assert normalize_query("  Ohio   State ") == "Ohio State"
    assert len(normalize_query("a" * 500)) == MAX_QUERY_LENGTH


def test_team_matches_substring_case_insensitively() -> None:
    """A fragment of the school name finds the team in any case."""
    team = TeamFactory.create(school="Alabama")
    TeamFactory.create(school="Oregon")
    assert [h.team for h in search_teams("alab")] == [team]


def test_team_matches_a_typo_with_trigrams() -> None:
    """A misspelling still finds the team through word similarity."""
    team = TeamFactory.create(school="Michigan State")
    TeamFactory.create(school="Oregon")
    assert [h.team for h in search_teams("Michigon")] == [team]


def test_team_matches_exact_abbreviation() -> None:
    """An abbreviation that is not part of the name matches exactly."""
    team = TeamFactory.create(school="Louisiana State", abbreviation="LSU")
    assert [h.team for h in search_teams("lsu")] == [team]


def test_team_results_are_ranked_and_limited() -> None:
    """The closest name comes first, and the limit caps each group."""
    near = TeamFactory.create(school="Texas")
    far = TeamFactory.create(school="Texas A&M Commerce")
    assert next(h.team for h in search_teams("Texas")) == near
    assert [h.team for h in search_teams("Texas", limit=1)] == [near]
    assert far in [h.team for h in search_teams("Texas")]


def test_player_hit_carries_the_latest_roster_row() -> None:
    """Context comes from the player's most recent season, not an older one."""
    player = PlayerFactory.create(name="Caleb Williams")
    old, new = SeasonFactory.create(year=2022), SeasonFactory.create(year=2023)
    PlayerSeasonFactory.create(
        player=player, season=old, team_season=TeamSeasonFactory.create(season=old)
    )
    latest = PlayerSeasonFactory.create(
        player=player, season=new, team_season=TeamSeasonFactory.create(season=new)
    )
    (hit,) = search_players("caleb")
    assert hit.player == player
    assert hit.latest == latest


def test_player_without_roster_rows_still_matches() -> None:
    """A player with no season rows is found, with no context."""
    player = PlayerFactory.create(name="Walk On")
    (hit,) = search_players("walk")
    assert hit.player == player
    assert hit.latest is None


def test_player_typo_matches() -> None:
    """Near-miss spellings find players too."""
    player = PlayerFactory.create(name="Jayden Daniels")
    assert [h.player for h in search_players("Jaydn Daniels")] == [player]


def test_short_query_returns_nothing_and_skips_the_database(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """One letter is too vague: no hits, no queries."""
    TeamFactory.create(school="Alabama")
    with django_assert_num_queries(0):
        results = search(" a ")
    assert results.is_empty
    assert results.query == "a"


def test_search_groups_teams_and_players() -> None:
    """One query returns both kinds."""
    team = TeamFactory.create(school="Clemson")
    player = PlayerFactory.create(name="Clemson Fan")
    results = search("clemson")
    assert [h.team for h in results.teams] == [team]
    assert [h.player for h in results.players] == [player]
    assert not results.is_empty
