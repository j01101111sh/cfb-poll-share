"""Tests for the net efficiency stats (offense minus what the team allows)."""

import pytest

from stats.models import StatDefinition, TeamSeason
from stats.services.derived_sql import is_rankable
from stats.services.derived_team_stats import EXPRESSIONS, derive_team_stats
from stats.services.leaderboard import LeaderboardQuery, run_leaderboard
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.stat_definition_specs import load_specs
from stats.tests.factories import (
    SeasonFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2025


def _net_keys() -> list[str]:
    """Return the key of every net stat."""
    return [key for key in EXPRESSIONS if key.startswith("team.net_")]


def _team(season_year: int, **values: float) -> TeamSeason:
    """Create a team season with stored stats named ``team.<name>``."""
    season = SeasonFactory.create(year=season_year)
    team_season = TeamSeasonFactory.create(season=season)
    return _fill(team_season, **values)


def _fill(team_season: TeamSeason, **values: float) -> TeamSeason:
    """Store ``values`` (``team.<name>``) on ``team_season``."""
    for name, value in values.items():
        definition = StatDefinition.objects.get(key="team." + name)
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=definition, value=value
        )
    return team_season


def test_every_net_stat_is_seeded_derived_and_higher_is_better() -> None:
    """Each net expression has a derived, higher-is-better definition."""
    specs = {spec.key: spec for spec in load_specs()}
    assert len(_net_keys()) == 24
    for key in _net_keys():
        spec = specs[key]
        assert spec.is_derived
        assert spec.higher_is_better
        assert spec.label.startswith("Net ")
        assert is_rankable(key)


def test_net_value_is_hand_computed() -> None:
    """Net success rate is offense minus allowed; havoc is created minus allowed."""
    values = {
        "team.off_success_rate": 0.50,
        "team.def_success_rate": 0.40,
        "team.def_havoc_total": 0.12,
        "team.off_havoc_total": 0.20,
        "team.total_yards": 4500,
        "team.off_plays": 750,
        "team.total_yards_allowed": 3000,
        "team.def_plays": 600,
    }
    derived = derive_team_stats(values)
    assert derived["team.net_success_rate"] == pytest.approx(0.10)
    # A lower allowed rate is good, so a team that allows less havoc nets more.
    assert derived["team.net_havoc"] == pytest.approx(-0.08)
    assert derived["team.net_yards_per_play"] == pytest.approx(6.0 - 5.0)


def test_net_value_is_missing_when_either_side_is_missing() -> None:
    """A null source gives no net value, never zero."""
    assert "team.net_ppa" not in derive_team_stats({"team.off_ppa": 0.2})
    assert "team.net_ppa" not in derive_team_stats({"team.def_ppa": 0.1})
    assert derive_team_stats({"team.off_ppa": 0.0, "team.def_ppa": 0.0})[
        "team.net_ppa"
    ] == pytest.approx(0.0)


def test_net_stat_sorts_and_ranks_in_sql() -> None:
    """Best net ranks first even though the allowed stat is lower-is-better."""
    seed_stat_definitions()
    season = SeasonFactory.create(year=YEAR)
    teams = {
        name: _fill(
            TeamSeasonFactory.create(season=season),
            off_success_rate=off,
            def_success_rate=allowed,
        )
        for name, off, allowed in [
            ("good", 0.50, 0.35),
            ("mid", 0.45, 0.42),
            ("bad", 0.40, 0.50),
        ]
    }
    # Offense only, so the net is missing and the team is not ranked.
    _fill(TeamSeasonFactory.create(season=season), off_success_rate=0.9)
    page = run_leaderboard(
        LeaderboardQuery(entity="team", season=YEAR, sort_key="team.net_success_rate")
    )
    assert [r.entity_id for r in page.rows] == [
        teams["good"].pk,
        teams["mid"].pk,
        teams["bad"].pk,
    ]
    assert [r.rank for r in page.rows] == [1, 2, 3]
    assert [r.sort_value for r in page.rows] == pytest.approx([0.15, 0.03, -0.10])
    assert page.total == 3


def test_net_stats_are_idempotent_to_seed() -> None:
    """Seeding again changes nothing and adds no duplicates."""
    seed_stat_definitions()
    count = StatDefinition.objects.filter(key__in=_net_keys()).count()
    assert count == len(_net_keys())
    seed_stat_definitions()
    assert StatDefinition.objects.filter(key__in=_net_keys()).count() == count
