"""Tests for the profile split, trend and percentile query services."""

from datetime import UTC, datetime, timedelta

import pytest
from pytest_django.fixtures import DjangoAssertNumQueries

from stats.models import Game, StatDefinition, TeamSeason
from stats.services.leaderboard import QualifierFilter
from stats.services.profile_games import InvalidProfileQueryError, Result, Venue
from stats.services.profile_percentile import (
    Cohort,
    position_group,
    stat_percentile,
)
from stats.services.profile_splits import player_splits, team_splits
from stats.services.profile_trends import player_trends, team_trends
from stats.tests.factories import (
    ConferenceFactory,
    GameFactory,
    PlayerGameStatFactory,
    PlayerSeasonFactory,
    PlayerSeasonStatFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

KICKOFF = datetime(2025, 9, 1, 19, 0, tzinfo=UTC)
YARDS = "team.total_yards"


def _yards() -> StatDefinition:
    """Create the total yards team stat."""
    return StatDefinitionFactory.create(key=YARDS, source_field="totalYards")


def _game(
    team: TeamSeason,
    *,
    week: int,
    points: tuple[int, int],
    home: bool = True,
    yards: float | None = None,
    stat: StatDefinition | None = None,
    **fields: object,
) -> Game:
    """Create a completed game for ``team`` with its score as (team, opponent)."""
    other = TeamSeasonFactory.create(season=team.season)
    sides = (
        {"home_team_season": team, "away_team_season": other}
        if home
        else {"home_team_season": other, "away_team_season": team}
    )
    own, against = points
    game = GameFactory.create(
        season=team.season,
        week=week,
        start_date=KICKOFF + timedelta(days=7 * week),
        completed=True,
        home_points=own if home else against,
        away_points=against if home else own,
        **sides,
        **fields,
    )
    if yards is not None and stat is not None:
        TeamGameStatFactory.create(
            game=game, team_season=team, stat_definition=stat, value=yards
        )
    return game


def _as_of(week: int) -> datetime:
    """Return a time just after the given week's kickoff."""
    return KICKOFF + timedelta(days=7 * week, hours=6)


def test_team_splits_cover_venue_conference_and_result() -> None:
    """Each split divides the games and averages the stat over its part."""
    stat = _yards()
    team = TeamSeasonFactory.create()
    _game(team, week=1, points=(30, 10), yards=400, stat=stat, conference_game=True)
    _game(team, week=2, points=(10, 20), home=False, yards=200, stat=stat)
    _game(team, week=3, points=(24, 21), yards=300, stat=stat, neutral_site=True)
    table = team_splits(team.pk, [YARDS])
    groups = {g.kind.value: {r.key: r for r in g.rows} for g in table.groups}
    assert table.games == 3
    assert groups["venue"]["home"].games == 1
    assert groups["venue"]["home"].stats[YARDS].value == 400
    assert groups["venue"]["away"].stats[YARDS].total == 200
    assert groups["venue"]["neutral"].games == 1
    assert groups["conference"]["conference"].games == 1
    assert groups["conference"]["non_conference"].stats[YARDS].value == 250
    assert groups["result"]["win"].stats[YARDS].total == 700
    assert groups["result"]["loss"].games == 1


def test_empty_split_part_has_no_values() -> None:
    """A part with no games is present, with no value."""
    stat = _yards()
    team = TeamSeasonFactory.create()
    _game(team, week=1, points=(30, 10), yards=400, stat=stat)
    away = next(
        r
        for g in team_splits(team.pk, [YARDS]).groups
        for r in g.rows
        if r.key == "away"
    )
    assert away.games == 0
    assert away.stats[YARDS].value is None


def test_ties_are_in_neither_result_part() -> None:
    """A tied game counts in no win or loss part."""
    stat = _yards()
    team = TeamSeasonFactory.create()
    _game(team, week=1, points=(20, 20), yards=100, stat=stat)
    table = team_splits(team.pk, [YARDS])
    result = next(g for g in table.groups if g.kind.value == "result")
    assert [r.games for r in result.rows] == [0, 0]
    assert table.games == 1


def test_derived_stat_is_evaluated_over_summed_inputs() -> None:
    """Yards per game divides total yards by games, not an average of ratios."""
    yards = _yards()
    StatDefinitionFactory.create(
        key="team.points_per_game",
        is_derived=True,
        source_endpoint="",
        source_field="",
    )
    team = TeamSeasonFactory.create()
    _game(team, week=1, points=(30, 10), yards=400, stat=yards)
    _game(team, week=2, points=(10, 20), yards=100, stat=yards)
    table = team_splits(team.pk, ["team.points_per_game"])
    wins = next(r for g in table.groups for r in g.rows if r.key == "win")
    assert wins.stats["team.points_per_game"].value == 30
    assert wins.stats["team.points_per_game"].total is None


def test_player_splits_count_a_missing_stat_as_zero() -> None:
    """A player's average is over games played, including games with 0."""
    stat = StatDefinitionFactory.create(
        key="player.rec_yards", entity="player", source_field="x"
    )
    other = StatDefinitionFactory.create(
        key="player.rec_tds", entity="player", source_field="y"
    )
    team = TeamSeasonFactory.create()
    player = PlayerSeasonFactory.create(team_season=team, position="WR")
    first = _game(team, week=1, points=(30, 10))
    second = _game(team, week=2, points=(30, 10))
    PlayerGameStatFactory.create(
        game=first, player_season=player, stat_definition=stat, value=100
    )
    PlayerGameStatFactory.create(
        game=second, player_season=player, stat_definition=other, value=1
    )
    table = player_splits(player.pk, [stat.key])
    home = next(r for g in table.groups for r in g.rows if r.key == "home")
    assert home.games == 2
    assert home.stats[stat.key].total == 100
    assert home.stats[stat.key].value == 50


def test_trend_has_game_and_to_date_values() -> None:
    """Each point carries the game value and the season to date through it."""
    stat = _yards()
    team = TeamSeasonFactory.create()
    _game(team, week=1, points=(30, 10), yards=400, stat=stat)
    _game(team, week=3, points=(10, 20), home=False, yards=200, stat=stat)
    points = team_trends(team.pk, [YARDS])[YARDS].points
    assert [p.week for p in points] == [1, 3]  # a bye week has no point
    assert [p.game_value for p in points] == [400, 200]
    assert [p.to_date_total for p in points] == [400, 600]
    assert [p.to_date_value for p in points] == [400, 300]
    assert points[0].result == Result.WIN
    assert points[1].venue == Venue.AWAY
    assert points[1].result == Result.LOSS


def test_player_trend_lists_games_with_box_score_rows() -> None:
    """A player's series has a point for each game the player has rows in."""
    stat = StatDefinitionFactory.create(
        key="player.rush_yards", entity="player", source_field="x"
    )
    team = TeamSeasonFactory.create()
    player = PlayerSeasonFactory.create(team_season=team, position="RB")
    played = _game(team, week=1, points=(30, 10))
    _game(team, week=2, points=(30, 10))
    PlayerGameStatFactory.create(
        game=played, player_season=player, stat_definition=stat, value=80
    )
    points = player_trends(player.pk, [stat.key])[stat.key].points
    assert [p.game_value for p in points] == [80]


def test_no_lookahead_games_after_as_of_are_excluded() -> None:
    """A game that starts after ``as_of`` never reaches splits or trends."""
    stat = _yards()
    team = TeamSeasonFactory.create()
    _game(team, week=1, points=(30, 10), yards=400, stat=stat)
    _game(team, week=2, points=(10, 20), yards=900, stat=stat)
    cutoff = _as_of(1)
    points = team_trends(team.pk, [YARDS], as_of=cutoff)[YARDS].points
    assert [p.game_value for p in points] == [400]
    assert team_splits(team.pk, [YARDS], as_of=cutoff).games == 1
    # A future kickoff with a premature score is also left out.
    assert len(team_trends(team.pk, [YARDS], as_of=_as_of(2))[YARDS].points) == 2


def test_cancelled_games_are_excluded() -> None:
    """A cancelled game has no line."""
    stat = _yards()
    team = TeamSeasonFactory.create()
    _game(team, week=1, points=(30, 10), yards=400, stat=stat, cancelled=True)
    assert team_trends(team.pk, [YARDS])[YARDS].points == ()


def test_invalid_stats_are_rejected() -> None:
    """Unknown, wrong-entity and unusable derived stats raise."""
    StatDefinitionFactory.create(key="player.x", entity="player", source_field="x")
    StatDefinitionFactory.create(
        key="team.not_expressed",
        is_derived=True,
        source_endpoint="",
        source_field="",
    )
    team = TeamSeasonFactory.create()
    for key in ("team.nope", "player.x", "team.not_expressed"):
        with pytest.raises(InvalidProfileQueryError):
            team_splits(team.pk, [key])


def test_query_count_is_constant(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """More games and stats do not add queries."""
    yards = _yards()
    other = StatDefinitionFactory.create(key="team.first_downs", source_field="fd")
    team = TeamSeasonFactory.create()
    for week in range(1, 4):
        game = _game(team, week=week, points=(30, 10), yards=300, stat=yards)
        TeamGameStatFactory.create(
            game=game, team_season=team, stat_definition=other, value=20
        )
    keys = [YARDS, other.key]
    with django_assert_num_queries(3):
        team_splits(team.pk, keys)
    with django_assert_num_queries(3):
        team_trends(team.pk, keys)
    for week in range(4, 9):
        _game(team, week=week, points=(30, 10), yards=300, stat=yards)
    with django_assert_num_queries(3):
        team_splits(team.pk, keys)
    with django_assert_num_queries(3):
        team_trends(team.pk, keys)


def test_player_query_count_is_constant(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """A player log costs four queries however many games."""
    stat = StatDefinitionFactory.create(
        key="player.rush_yards", entity="player", source_field="x"
    )
    team = TeamSeasonFactory.create()
    player = PlayerSeasonFactory.create(team_season=team)
    for week in range(1, 6):
        PlayerGameStatFactory.create(
            game=_game(team, week=week, points=(30, 10)),
            player_season=player,
            stat_definition=stat,
            value=10,
        )
    with django_assert_num_queries(4):
        player_splits(player.pk, [stat.key])
    with django_assert_num_queries(4):
        player_trends(player.pk, [stat.key])


def _team_values(
    stat: StatDefinition, values: list[float], **fields: object
) -> list[TeamSeason]:
    """Create team seasons in one season with the stat set."""
    season = SeasonFactory.create(year=2025)
    seasons = []
    for value in values:
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(), **fields
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=stat, value=value
        )
        seasons.append(team_season)
    return seasons


def test_percentile_uses_leaderboard_rules() -> None:
    """Ties share a rank and the percentile is the share strictly worse."""
    stat = StatDefinitionFactory.create(key=YARDS, source_field="x")
    teams = _team_values(stat, [90, 80, 80, 70])
    best = stat_percentile("team", teams[0].pk, YARDS, Cohort.FBS)
    tied = stat_percentile("team", teams[1].pk, YARDS, Cohort.FBS)
    worst = stat_percentile("team", teams[3].pk, YARDS, Cohort.FBS)
    assert best is not None
    assert tied is not None
    assert worst is not None
    assert (best.rank, best.percentile, best.cohort_size) == (1, 100.0, 4)
    assert (tied.rank, tied.percentile) == (2, 33.3)
    assert (worst.rank, worst.percentile) == (4, 0.0)


def test_percentile_is_adjusted_for_polarity() -> None:
    """A low value is the best when lower is better."""
    stat = StatDefinitionFactory.create(
        key="team.turnovers_lost", source_field="x", higher_is_better=False
    )
    teams = _team_values(stat, [5, 10, 15])
    low = stat_percentile("team", teams[0].pk, stat.key, Cohort.FBS)
    assert low is not None
    assert (low.rank, low.percentile) == (1, 100.0)


def test_percentile_conference_cohort_and_membership() -> None:
    """A conference cohort holds only that conference; non-members get None."""
    stat = StatDefinitionFactory.create(key=YARDS, source_field="x")
    conference = ConferenceFactory.create()
    inside = _team_values(stat, [10, 20], conference=conference)
    _team_values(stat, [30])
    result = stat_percentile("team", inside[0].pk, YARDS, Cohort.CONFERENCE)
    assert result is not None
    assert (result.cohort_size, result.percentile) == (2, 0.0)
    fcs = TeamSeasonFactory.create(classification="fcs", season=inside[0].season)
    TeamSeasonStatFactory.create(team_season=fcs, stat_definition=stat, value=99)
    assert stat_percentile("team", fcs.pk, YARDS, Cohort.FBS) is None


def test_percentile_of_a_cohort_of_one_is_best() -> None:
    """A lone team has nobody to compare with and is called the best."""
    stat = StatDefinitionFactory.create(key=YARDS, source_field="x")
    team = _team_values(stat, [10])[0]
    result = stat_percentile("team", team.pk, YARDS, Cohort.FBS)
    assert result is not None
    assert result.percentile == 100.0


def test_percentile_none_without_a_value() -> None:
    """A subject with no value for the stat has no percentile."""
    stat = StatDefinitionFactory.create(key=YARDS, source_field="x")
    _team_values(stat, [10])
    bare = TeamSeasonFactory.create(season=SeasonFactory.create(year=2025))
    assert stat_percentile("team", bare.pk, YARDS, Cohort.FBS) is None
    assert stat_percentile("team", 0, YARDS, Cohort.FBS) is None


def test_percentile_of_a_derived_stat() -> None:
    """A derived stat ranks through its SQL expression."""
    StatDefinitionFactory.create(
        key="team.sacks_per_game", is_derived=True, source_endpoint="", source_field=""
    )
    sacks = StatDefinitionFactory.create(key="team.sacks", source_field="s")
    games = StatDefinitionFactory.create(key="team.games", source_field="g")
    season = SeasonFactory.create(year=2025)
    teams = []
    for total in (10, 30):
        team = TeamSeasonFactory.create(season=season)
        TeamSeasonStatFactory.create(
            team_season=team, stat_definition=sacks, value=total
        )
        TeamSeasonStatFactory.create(team_season=team, stat_definition=games, value=10)
        teams.append(team)
    top = stat_percentile("team", teams[1].pk, "team.sacks_per_game", Cohort.FBS)
    assert top is not None
    assert (top.value, top.rank, top.percentile) == (3.0, 1, 100.0)


def test_player_percentile_by_position_group() -> None:
    """Position-group cohorts only hold players of the same group."""
    stat = StatDefinitionFactory.create(
        key="player.rush_yards", entity="player", source_field="x"
    )
    season = SeasonFactory.create(year=2025)
    players = []
    for position, value in (("RB", 100), ("FB", 50), ("QB", 900)):
        player = PlayerSeasonFactory.create(
            team_season=TeamSeasonFactory.create(season=season), position=position
        )
        PlayerSeasonStatFactory.create(
            player_season=player, stat_definition=stat, value=value
        )
        players.append(player)
    rb = stat_percentile("player", players[0].pk, stat.key, Cohort.POSITION_GROUP)
    everyone = stat_percentile("player", players[0].pk, stat.key, Cohort.FBS)
    assert rb is not None
    assert everyone is not None
    assert (rb.cohort_size, rb.percentile) == (2, 100.0)
    assert (everyone.cohort_size, everyone.rank) == (3, 2)
    assert position_group("ATH") is None


def test_player_percentile_drops_cohort_below_the_qualifier() -> None:
    """A qualifier removes players under the minimum sample from the cohort."""
    rate = StatDefinitionFactory.create(
        key="player.rate", entity="player", source_field="rate"
    )
    sample = StatDefinitionFactory.create(
        key="player.attempts", entity="player", source_field="attempts"
    )
    season = SeasonFactory.create(year=2025)
    seasons = []
    for value, attempts in ((0.5, 100), (0.9, 5), (0.7, 80)):
        player = PlayerSeasonFactory.create(
            team_season=TeamSeasonFactory.create(season=season)
        )
        PlayerSeasonStatFactory.create(
            player_season=player, stat_definition=rate, value=value
        )
        PlayerSeasonStatFactory.create(
            player_season=player, stat_definition=sample, value=attempts
        )
        seasons.append(player)
    qualifier = QualifierFilter(stat_key=sample.key, minimum=50)
    kept = stat_percentile("player", seasons[0].pk, rate.key, Cohort.FBS, qualifier)
    assert kept is not None
    assert (kept.rank, kept.cohort_size, kept.percentile) == (2, 2, 0.0)
    # The 5-attempt player is under the minimum, so has no standing at all.
    assert (
        stat_percentile("player", seasons[1].pk, rate.key, Cohort.FBS, qualifier)
        is None
    )
    unfiltered = stat_percentile("player", seasons[0].pk, rate.key, Cohort.FBS)
    assert unfiltered is not None
    assert unfiltered.cohort_size == 3


def test_games_played_qualifier_counts_box_score_games() -> None:
    """The ``player.games_played`` sample is the player's distinct games."""
    stat = StatDefinitionFactory.create(
        key="player.rush_yards", entity="player", source_field="x"
    )
    season = SeasonFactory.create(year=2025)
    played = PlayerSeasonFactory.create(
        team_season=TeamSeasonFactory.create(season=season)
    )
    bench = PlayerSeasonFactory.create(
        team_season=TeamSeasonFactory.create(season=season)
    )
    for player in (played, bench):
        PlayerSeasonStatFactory.create(
            player_season=player, stat_definition=stat, value=10
        )
    for _ in range(2):
        PlayerGameStatFactory.create(player_season=played, stat_definition=stat)
    result = stat_percentile(
        "player",
        played.pk,
        stat.key,
        Cohort.FBS,
        QualifierFilter(stat_key="player.games_played", minimum=2),
    )
    assert result is not None
    assert result.cohort_size == 1


def test_team_percentile_rejects_a_qualifier() -> None:
    """Only player stats have a minimum sample."""
    stat = StatDefinitionFactory.create(key=YARDS, source_field="x")
    team = _team_values(stat, [1])[0]
    with pytest.raises(InvalidProfileQueryError):
        stat_percentile(
            "team", team.pk, YARDS, Cohort.FBS, QualifierFilter(stat_key="x", minimum=1)
        )


def test_percentile_rejects_bad_requests() -> None:
    """Unknown stats, wrong entities and team position groups raise."""
    stat = StatDefinitionFactory.create(key=YARDS, source_field="x")
    team = _team_values(stat, [1])[0]
    with pytest.raises(InvalidProfileQueryError):
        stat_percentile("team", team.pk, "team.nope", Cohort.FBS)
    with pytest.raises(InvalidProfileQueryError):
        stat_percentile("player", team.pk, YARDS, Cohort.FBS)
    with pytest.raises(InvalidProfileQueryError):
        stat_percentile("team", team.pk, YARDS, Cohort.POSITION_GROUP)
    with pytest.raises(InvalidProfileQueryError):
        stat_percentile("coach", team.pk, YARDS, Cohort.FBS)


def test_percentile_query_count_is_constant(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """The cohort size does not change the query count."""
    stat = StatDefinitionFactory.create(key=YARDS, source_field="x")
    small = _team_values(stat, [1, 2])[0]
    with django_assert_num_queries(4):
        stat_percentile("team", small.pk, YARDS, Cohort.FBS)
    big = _team_values(stat, list(range(10, 40)))[0]
    with django_assert_num_queries(4):
        stat_percentile("team", big.pk, YARDS, Cohort.FBS)
