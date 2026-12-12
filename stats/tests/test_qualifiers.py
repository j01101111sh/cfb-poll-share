"""Tests for sample-basis qualifiers: sample stat, season scaling, overrides."""

import pytest

from stats.models import StatDefinition
from stats.services.leaderboard import (
    PLAYER_GAMES_KEY,
    LeaderboardQuery,
    run_leaderboard,
)
from stats.services.qualifiers import (
    FULL_SEASON_GAMES,
    resolve_qualifier,
    sample_stat_key,
    scaled_minimum,
    season_progress,
)
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.tests.factories import (
    PlayerSeasonFactory,
    PlayerSeasonStatFactory,
    SeasonFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2025


def _definition(key: str) -> StatDefinition:
    """Return the seeded definition for ``key``."""
    seed_stat_definitions()
    return StatDefinition.objects.get(key=key)


def _games_played(games: float) -> None:
    """Store ``team.games`` for a new team of the test season."""
    season = SeasonFactory.create(year=YEAR)
    TeamSeasonStatFactory.create(
        team_season=TeamSeasonFactory.create(season=season, team=TeamFactory.create()),
        stat_definition=_definition("team.games"),
        value=games,
    )


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("team.off_ppa", "team.off_plays"),
        ("team.def_ppa", "team.def_plays"),
        ("team.yards_per_play", "team.off_plays"),
        ("team.yards_per_play_allowed", "team.def_plays"),
        ("team.total_yards_per_game", "team.games"),
        ("team.kick_return_average", "team.kick_returns"),
        ("team.punt_return_average", "team.punt_returns"),
        ("player.passing_completion_pct", "player.passing_attempts"),
        ("player.rushing_yards_per_carry", "player.rushing_carries"),
        ("player.receiving_yards_per_reception", "player.receiving_receptions"),
        ("player.field_goal_pct", "player.field_goals_attempted"),
        ("player.yards_per_punt", "player.punts"),
        ("player.kick_return_average", "player.kick_returns"),
        ("player.punt_return_average", "player.punt_returns"),
        ("team.total_yards", None),
        ("player.passing_yards", None),
    ],
)
def test_sample_stat_follows_the_basis(key: str, expected: str | None) -> None:
    """Each basis maps to the stat that counts its sample."""
    assert sample_stat_key(_definition(key)) == expected


def test_every_seeded_minimum_has_a_stored_or_known_sample_stat() -> None:
    """A stat with a default minimum always resolves to a sample stat."""
    seed_stat_definitions()
    stored = set(
        StatDefinition.objects.filter(is_derived=False).values_list("key", flat=True)
    )
    for definition in StatDefinition.objects.filter(
        default_qualifier_minimum__isnull=False
    ):
        key = sample_stat_key(definition)
        assert key is not None, definition.key
        assert key in stored | {PLAYER_GAMES_KEY}, definition.key


def test_every_team_rate_has_a_default_minimum() -> None:
    """No team rate is left without a minimum sample."""
    seed_stat_definitions()
    assert not StatDefinition.objects.filter(
        is_rate=True, entity="team", default_qualifier_minimum__isnull=True
    ).exists()


@pytest.mark.parametrize(
    ("games", "expected"), [(0, 0.0), (6, 0.5), (12, 1.0), (14, 1.0)]
)
def test_season_progress_follows_the_most_games_played(
    games: float, expected: float
) -> None:
    """Progress is the most games any team has played over a full season."""
    _games_played(games)
    assert season_progress(YEAR) == expected


def test_season_progress_is_complete_when_no_games_are_stored() -> None:
    """With no games stored the minimum is not silently waived."""
    assert season_progress(YEAR) == 1.0


def test_scaled_minimum_rounds_up() -> None:
    """A fractional minimum rounds up, so a small sample never slips under."""
    assert scaled_minimum(100, 0.5) == 50
    assert scaled_minimum(100, 1 / FULL_SEASON_GAMES) == 9


def test_default_minimum_is_scaled_to_games_played() -> None:
    """Halfway through a season the default minimum is halved."""
    _games_played(6)
    resolved = resolve_qualifier(_definition("player.passing_yards_per_attempt"), YEAR)
    assert resolved is not None
    assert resolved.qualifier.stat_key == "player.passing_attempts"
    assert (resolved.default_minimum, resolved.minimum) == (100, 50)
    assert resolved.scaled_default == 50
    assert not resolved.customized


def test_user_minimum_is_used_as_given() -> None:
    """A minimum typed in the filter bar is not scaled."""
    _games_played(6)
    resolved = resolve_qualifier(
        _definition("player.passing_yards_per_attempt"), YEAR, minimum=80
    )
    assert resolved is not None
    assert (resolved.minimum, resolved.scaled_default, resolved.customized) == (
        80,
        50,
        True,
    )


def test_zero_minimum_turns_the_qualifier_off() -> None:
    """Lowering the minimum to zero ranks everyone."""
    definition = _definition("player.passing_yards_per_attempt")
    assert resolve_qualifier(definition, YEAR, minimum=0) is None


def test_stat_without_a_basis_has_no_qualifier() -> None:
    """Counting stats are never qualified, even if a user asks for a minimum."""
    assert resolve_qualifier(_definition("team.total_yards"), YEAR, minimum=5) is None


def test_basis_without_a_default_falls_back_to_the_user_minimum() -> None:
    """A rate with no default is unqualified until the user chooses a minimum."""
    definition = _definition("team.off_ppa")
    StatDefinition.objects.filter(pk=definition.pk).update(
        default_qualifier_minimum=None
    )
    definition.refresh_from_db()
    assert resolve_qualifier(definition, YEAR) is None
    resolved = resolve_qualifier(definition, YEAR, minimum=100)
    assert resolved is not None
    assert resolved.default_minimum is None


def test_resolved_qualifier_drives_a_team_leaderboard() -> None:
    """A team with too few plays is unranked once the resolved qualifier is used."""
    ppa, plays = _definition("team.off_ppa"), _definition("team.off_plays")
    season = SeasonFactory.create(year=YEAR)
    for school, value, sample in (("Big", 0.2, 900), ("Tiny", 0.9, 40)):
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=ppa, value=value
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=plays, value=sample
        )
    resolved = resolve_qualifier(ppa, YEAR)
    assert resolved is not None
    ranked = run_leaderboard(
        LeaderboardQuery(
            entity="team", season=YEAR, sort_key=ppa.key, qualifier=resolved.qualifier
        )
    )
    assert [r.name for r in ranked.rows] == ["Big"]
    everyone = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key=ppa.key,
            qualifier=resolved.qualifier,
            include_unqualified=True,
        )
    )
    assert [(r.name, r.rank) for r in everyone.rows] == [("Big", 1), ("Tiny", None)]


def test_resolved_qualifier_drives_a_player_leaderboard() -> None:
    """A player below the scaled attempts minimum is unranked."""
    _games_played(6)
    ypa = _definition("player.passing_yards_per_attempt")
    attempts = _definition("player.passing_attempts")
    season = SeasonFactory.create(year=YEAR)
    for value, sample in ((8.0, 60), (12.0, 30)):
        player_season = PlayerSeasonFactory.create(team_season__season=season)
        PlayerSeasonStatFactory.create(
            player_season=player_season, stat_definition=ypa, value=value
        )
        PlayerSeasonStatFactory.create(
            player_season=player_season, stat_definition=attempts, value=sample
        )
    resolved = resolve_qualifier(ypa, YEAR)
    assert resolved is not None
    page = run_leaderboard(
        LeaderboardQuery(
            entity="player", season=YEAR, sort_key=ypa.key, qualifier=resolved.qualifier
        )
    )
    assert [r.sort_value for r in page.rows] == [8.0]


def test_resolved_qualifier_drives_a_derived_team_leaderboard() -> None:
    """A derived per-game stat qualifies on the team's games played."""
    per_game = _definition("team.total_yards_per_game")
    yards, games = _definition("team.total_yards"), _definition("team.games")
    season = SeasonFactory.create(year=YEAR)
    for school, total, played in (("Full", 3000, 12), ("Short", 900, 2)):
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=yards, value=total
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=games, value=played
        )
    resolved = resolve_qualifier(per_game, YEAR)
    assert resolved is not None
    page = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key=per_game.key,
            qualifier=resolved.qualifier,
            include_unqualified=True,
        )
    )
    assert [(r.name, r.rank, r.qualified) for r in page.rows] == [
        ("Full", 1, True),
        ("Short", None, False),
    ]


def test_team_return_averages_rank_with_a_minimum_of_returns() -> None:
    """Yards per punt return sorts in SQL and drops teams below the minimum (#572)."""
    seed_stat_definitions()
    average = StatDefinition.objects.get(key="team.punt_return_average")
    season = SeasonFactory.create(year=YEAR)
    # (school, return yards, returns): the 3-return team averages 30, but is too small.
    for school, total, count in (("Big", 120, 12), ("Better", 180, 12), ("Few", 90, 3)):
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        for key, value in (
            ("team.punt_return_yards", total),
            ("team.punt_returns", count),
        ):
            TeamSeasonStatFactory.create(
                team_season=team_season,
                stat_definition=StatDefinition.objects.get(key=key),
                value=value,
            )
    resolved = resolve_qualifier(average, YEAR)
    assert resolved is not None
    assert resolved.basis == "returns"
    page = run_leaderboard(
        LeaderboardQuery(
            entity="team",
            season=YEAR,
            sort_key=average.key,
            qualifier=resolved.qualifier,
            include_unqualified=True,
        )
    )
    assert [(r.name, r.rank, r.sort_value) for r in page.rows] == [
        ("Better", 1, 15.0),
        ("Big", 2, 10.0),
        ("Few", None, 30.0),
    ]
