"""Tests for the net versions of offense/defense efficiency stats (E14-05)."""

import pytest

from rankings.models import RankingConfig
from rankings.services.compute import compute_ranking
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import Season, StatDefinition, TeamSeason
from stats.services.derived_team_stats import (
    EXPRESSIONS,
    NET_PAIRS,
    derive_team_stats,
    input_keys,
)
from stats.services.leaderboard import LeaderboardQuery, run_leaderboard
from stats.services.leaderboard_tabs import TABS
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.stat_definition_specs import load_specs
from stats.tests.factories import (
    SeasonFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2025


@pytest.fixture(autouse=True)
def seeded() -> None:
    """Load the real stat definitions, so the tests use the shipped file."""
    seed_stat_definitions()


def _team(season: Season, **values: float) -> TeamSeason:
    """Create a team season with the given stored stats (``team.<name>``)."""
    team_season = TeamSeasonFactory.create(season=season)
    for name, value in values.items():
        TeamSeasonStatFactory.create(
            team_season=team_season,
            stat_definition=StatDefinition.objects.get(key=f"team.{name}"),
            value=value,
        )
    return team_season


def _query(key: str) -> LeaderboardQuery:
    """Build a team leaderboard query sorted by ``key``."""
    return LeaderboardQuery(entity="team", season=YEAR, sort_key=key)


def test_every_pair_has_a_derived_higher_is_better_definition() -> None:
    """Each net stat is derived, has no source, and ranks high to low."""
    specs = {spec.key: spec for spec in load_specs()}
    for name, better, worse in NET_PAIRS:
        net, good, bad = specs[f"team.net_{name}"], specs[better], specs[worse]
        assert net.is_derived
        assert (net.source_endpoint, net.source_field) == ("", "")
        assert net.higher_is_better
        # The first operand is the better-when-higher side, so net is "good - bad".
        assert good.higher_is_better
        assert not bad.higher_is_better
        assert (net.unit, net.category, net.decimals) == (
            good.unit,
            good.category,
            good.decimals,
        )
        assert net.default_qualifier_minimum == good.default_qualifier_minimum
        assert net.key in EXPRESSIONS


def test_audit_every_offense_defense_efficiency_pair_has_a_net() -> None:
    """A new off_/def_ rate pair without a net stat fails here, so none is forgotten."""
    specs = {spec.key: spec for spec in load_specs()}
    paired = {
        key[len("team.off_") :]
        for key, spec in specs.items()
        if key.startswith("team.off_")
        and spec.is_rate
        and not spec.is_derived
        and f"team.def_{key[len('team.off_') :]}" in specs
    }
    covered = {name for name, _, _ in NET_PAIRS}
    assert paired <= covered
    assert covered - paired == {"yards_per_play"}


def test_net_stats_read_only_stored_inputs() -> None:
    """Nothing new is stored: every input is a synced stat in the file."""
    stored = {spec.key for spec in load_specs() if not spec.is_derived}
    for name, _, _ in NET_PAIRS:
        assert input_keys(EXPRESSIONS[f"team.net_{name}"]) <= stored


def test_net_values_python_matches_hand_computation() -> None:
    """Offense minus defense, and created minus suffered for havoc."""
    derived = derive_team_stats(
        {
            "team.off_success_rate": 0.5,
            "team.def_success_rate": 0.4,
            "team.off_havoc_total": 0.1,
            "team.def_havoc_total": 0.25,
            "team.total_yards": 4500,
            "team.off_plays": 750,
            "team.total_yards_allowed": 3000,
            "team.def_plays": 600,
        }
    )
    assert derived["team.net_success_rate"] == pytest.approx(0.1)
    assert derived["team.net_havoc_total"] == pytest.approx(0.15)
    assert derived["team.net_yards_per_play"] == pytest.approx(1.0)  # 6.0 - 5.0
    assert "team.net_ppa" not in derived


def test_net_stat_ranks_in_sql_with_the_right_direction() -> None:
    """The SQL value matches hand math, and the best net ranks first.

    The allowed stat is lower-is-better on its own, but net is higher-is-better.
    """
    season = SeasonFactory.create(year=YEAR)
    best = _team(season, off_success_rate=0.50, def_success_rate=0.30)
    middle = _team(season, off_success_rate=0.60, def_success_rate=0.55)
    worst = _team(season, off_success_rate=0.40, def_success_rate=0.50)
    page = run_leaderboard(_query("team.net_success_rate"))
    assert page.direction == "descending"
    assert [(row.entity_id, row.rank) for row in page.rows] == [
        (best.pk, 1),
        (middle.pk, 2),
        (worst.pk, 3),
    ]
    assert [row.sort_value for row in page.rows] == pytest.approx([0.2, 0.05, -0.1])


def test_net_havoc_is_created_minus_suffered() -> None:
    """Havoc created by the defense minus havoc suffered by the offense."""
    season = SeasonFactory.create(year=YEAR)
    team = _team(season, def_havoc_total=0.2, off_havoc_total=0.1)
    page = run_leaderboard(_query("team.net_havoc_total"))
    assert page.rows[0].entity_id == team.pk
    assert page.rows[0].sort_value == pytest.approx(0.1)


def test_net_yards_per_play_uses_the_derived_inputs() -> None:
    """A net of two derived stats still computes in SQL from their stored inputs."""
    season = SeasonFactory.create(year=YEAR)
    team = _team(
        season,
        total_yards=4500,
        off_plays=750,
        total_yards_allowed=3000,
        def_plays=600,
    )
    page = run_leaderboard(_query("team.net_yards_per_play"))
    assert [(row.entity_id, row.sort_value) for row in page.rows] == [(team.pk, 1.0)]


def test_missing_input_gives_no_value_not_zero() -> None:
    """With either side missing the net is null: the team is unranked, not 0."""
    season = SeasonFactory.create(year=YEAR)
    full = _team(season, off_ppa=0.2, def_ppa=0.1)
    _team(season, off_ppa=0.3)  # defense missing
    _team(season, def_ppa=0.1)  # offense missing
    page = run_leaderboard(_query("team.net_ppa"))
    assert [row.entity_id for row in page.rows] == [full.pk]
    assert page.total == 1
    assert derive_team_stats({"team.off_ppa": 0.3}).get("team.net_ppa") is None


def test_net_stat_works_as_a_ranking_component() -> None:
    """A recipe can score teams on a net stat, higher net first."""
    season = SeasonFactory.create(year=YEAR)
    strong = _team(season, off_ppa=0.3, def_ppa=0.0)
    weak = _team(season, off_ppa=0.1, def_ppa=0.2)
    config: RankingConfig = RankingConfigFactory.create(season=season)
    RankingComponentFactory.create(
        config=config, stat=StatDefinition.objects.get(key="team.net_ppa")
    )
    config.refresh_from_db()
    scores = compute_ranking(config).result.scores
    assert [s.team_id for s in scores] == [strong.team_id, weak.team_id]


def test_net_stats_are_in_the_column_picker_next_to_their_sources() -> None:
    """Efficiency tab lists net PPA and success rate; every listed key exists."""
    efficiency = next(tab for tab in TABS if tab.slug == "efficiency")
    keys = efficiency.stat_keys
    assert "team.net_ppa" in keys
    assert "team.net_success_rate" in keys
    explosive = keys.index("team.def_explosiveness")
    assert keys[explosive + 1] == "team.net_explosiveness"
    known = set(StatDefinition.objects.values_list("key", flat=True))
    assert {key for tab in TABS for key in tab.stat_keys} <= known


def test_reseeding_is_idempotent() -> None:
    """A second seed changes nothing and adds no rows."""
    before = StatDefinition.objects.filter(key__startswith="team.net_").count()
    assert before == len(NET_PAIRS)
    ids = set(StatDefinition.objects.values_list("pk", flat=True))
    seed_stat_definitions()
    assert StatDefinition.objects.filter(key__startswith="team.net_").count() == before
    assert set(StatDefinition.objects.values_list("pk", flat=True)) == ids
