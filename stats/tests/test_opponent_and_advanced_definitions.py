"""Tests for the opponent-side and extra advanced stat definitions."""

from stats.services.stat_definition_specs import StatDefinitionSpec, load_specs
from stats.services.stat_ranges import out_of_range

# Fields CFBD reported that had no definition before these were added.
OPPONENT_FIELDS = [
    "fourthDownConversionsOpponent",
    "fourthDownsOpponent",
    "fumblesLostOpponent",
    "fumblesRecoveredOpponent",
    "interceptionTDsOpponent",
    "interceptionYardsOpponent",
    "interceptionsOpponent",
    "kickReturnTDsOpponent",
    "kickReturnYardsOpponent",
    "kickReturnsOpponent",
    "passAttemptsOpponent",
    "passCompletionsOpponent",
    "passesInterceptedOpponent",
    "penaltiesOpponent",
    "penaltyYardsOpponent",
    "possessionTimeOpponent",
    "puntReturnTDsOpponent",
    "puntReturnYardsOpponent",
    "puntReturnsOpponent",
    "rushingAttemptsOpponent",
    "tacklesForLossOpponent",
    "thirdDownConversionsOpponent",
    "thirdDownsOpponent",
    "turnoversOpponent",
]

ADVANCED_FIELDS = [
    "fieldPosition.averagePredictedPoints",
    "lineYardsTotal",
    "openFieldYardsTotal",
    "passingDowns.explosiveness",
    "passingDowns.rate",
    "passingPlays.rate",
    "passingPlays.totalPPA",
    "rushingPlays.rate",
    "rushingPlays.totalPPA",
    "secondLevelYardsTotal",
    "standardDowns.explosiveness",
    "standardDowns.rate",
    "totalOpportunies",
]


def _by_source() -> dict[tuple[str, str], StatDefinitionSpec]:
    """Return every spec keyed by its source endpoint and field."""
    return {(s.source_endpoint, s.source_field): s for s in load_specs()}


def test_every_opponent_season_field_has_a_definition() -> None:
    """Each opponent field that CFBD sends maps to one team stat."""
    specs = _by_source()
    for field in OPPONENT_FIELDS:
        assert ("stats/season", field) in specs, field


def test_opponent_stats_mirror_their_own_side() -> None:
    """An opponent stat has the opposite polarity and the same unit as its own."""
    specs = _by_source()
    for field in OPPONENT_FIELDS:
        opponent = specs[("stats/season", field)]
        own = specs[("stats/season", field.removesuffix("Opponent"))]
        assert opponent.key == "team.opp_" + own.key.removeprefix("team.")
        assert opponent.unit == own.unit
        assert opponent.higher_is_better is not own.higher_is_better


def test_every_advanced_field_has_a_definition_on_both_sides() -> None:
    """Each advanced field maps for offense and defense, with opposite polarity."""
    specs = _by_source()
    for field in ADVANCED_FIELDS:
        offense = specs[("stats/season/advanced", f"offense.{field}")]
        defense = specs[("stats/season/advanced", f"defense.{field}")]
        assert offense.key.startswith("team.off_")
        assert defense.key.startswith("team.def_")
        if not field.endswith(".rate"):
            # Play-mix shares are neither good nor bad; the rest mirror.
            assert offense.higher_is_better is not defense.higher_is_better
    assert ("stats/season/advanced", "defense.passingDowns.totalPPA") in specs


def test_interception_average_is_stored_like_other_return_averages() -> None:
    """The player interception average is a yards-per-return rate."""
    spec = _by_source()[("stats/player/season", "interceptions/AVG")]
    assert (spec.unit, spec.is_rate, spec.sample_basis) == ("yards", True, "returns")


def test_new_total_ppa_stats_get_season_total_range() -> None:
    """Season-total PPA keys accept values beyond the per-play range."""
    for key in (
        "team.off_passing_total_ppa",
        "team.def_rushing_total_ppa",
        "team.def_passing_downs_total_ppa",
    ):
        assert not out_of_range("ppa", 120.5, key)
        assert out_of_range("ppa", 120.5)


def test_predicted_points_can_be_negative() -> None:
    """Average predicted points of field position run below zero, so use ppa."""
    specs = {s.key: s for s in load_specs()}
    for key in ("team.off_avg_predicted_points", "team.def_avg_predicted_points"):
        assert specs[key].unit == "ppa"
        assert not out_of_range(specs[key].unit, -0.6, key)
