"""Tests for derived team stats."""

import pytest

from stats.models import StatDefinition, TeamSeasonStat
from stats.services.derived_team_stats import (
    CALCULATIONS,
    derive_team_stats,
    team_season_values,
)
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.stat_definition_specs import load_specs
from stats.tests.factories import TeamSeasonFactory

pytestmark = pytest.mark.django_db


def test_every_calculation_has_a_derived_definition() -> None:
    """Each computed key is flagged ``is_derived`` in the definitions file."""
    derived = {spec.key for spec in load_specs() if spec.is_derived}
    assert set(CALCULATIONS) <= derived


def test_every_calculation_reads_only_synced_stats() -> None:
    """Inputs are stored stats, so the keys they read exist in the file."""
    synced = {spec.key for spec in load_specs() if not spec.is_derived}
    inputs = {
        "team.games",
        "team.total_yards",
        "team.passing_yards",
        "team.rushing_yards",
        "team.total_yards_allowed",
        "team.passing_yards_allowed",
        "team.rushing_yards_allowed",
        "team.sacks",
        "team.penalty_yards",
        "team.off_plays",
        "team.def_plays",
        "team.interceptions",
        "team.fumbles_recovered",
        "team.turnovers_lost",
        "team.third_down_conversions",
        "team.third_downs",
    }
    assert inputs <= synced


def test_derives_rates_and_margins() -> None:
    """Per-game, per-play and turnover figures come out of the stored values."""
    derived = derive_team_stats(
        {
            "team.games": 10,
            "team.total_yards": 4500,
            "team.off_plays": 750,
            "team.total_yards_allowed": 3000,
            "team.def_plays": 600,
            "team.interceptions": 8,
            "team.fumbles_recovered": 4,
            "team.turnovers_lost": 7,
            "team.third_down_conversions": 60,
            "team.third_downs": 150,
            "team.sacks": 25,
        }
    )
    assert derived["team.total_yards_per_game"] == 450
    assert derived["team.yards_per_play"] == 6
    assert derived["team.yards_per_play_allowed"] == 5
    assert derived["team.takeaways"] == 12
    assert derived["team.turnover_margin"] == 5
    assert derived["team.turnover_margin_per_game"] == 0.5
    assert derived["team.third_down_rate"] == 0.4
    assert derived["team.sacks_per_game"] == 2.5


def test_missing_inputs_and_zero_divisors_are_omitted() -> None:
    """No input or a zero divisor means no value, never zero."""
    assert derive_team_stats({}) == {}
    assert "team.total_yards_per_game" not in derive_team_stats(
        {"team.games": 0, "team.total_yards": 100}
    )
    assert "team.turnover_margin" not in derive_team_stats({"team.interceptions": 1})


def test_team_season_values_merges_stored_and_derived() -> None:
    """The combined view holds stored stats and the derived ones."""
    seed_stat_definitions()
    team_season = TeamSeasonFactory.create()
    for key, value in [("team.games", 10.0), ("team.sacks", 25.0)]:
        TeamSeasonStat.objects.create(
            team_season=team_season,
            stat_definition=StatDefinition.objects.get(key=key),
            value=value,
        )
    values = team_season_values(team_season.pk)
    assert values["team.sacks"] == 25
    assert values["team.sacks_per_game"] == 2.5
