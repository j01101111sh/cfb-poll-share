"""Tests for the leaderboard query service."""

import pytest
from pytest_django.fixtures import DjangoAssertNumQueries

from stats.models import Classification, Season, StatDefinition, TeamSeason
from stats.services.derived_team_stats import EXPRESSIONS, evaluate, input_keys
from stats.services.game_totals import (
    GAME_KEYS,
    GAMES_KEY,
    LOSSES_KEY,
    OPP_WIN_PCT_KEY,
    POINTS_AGAINST_KEY,
    POINTS_FOR_KEY,
    WIN_CREDIT_KEY,
    WINS_KEY,
)
from stats.services.leaderboard import (
    MAX_PAGE_SIZE,
    PLAYER_GAMES_KEY,
    InvalidLeaderboardQueryError,
    LeaderboardFilters,
    LeaderboardPage,
    LeaderboardQuery,
    QualifierFilter,
    run_leaderboard,
)
from stats.tests.factories import (
    ConferenceFactory,
    GameFactory,
    PlayerFactory,
    PlayerGameStatFactory,
    PlayerSeasonFactory,
    PlayerSeasonStatFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

YEAR = 2025


def _stat(key: str = "team.test_stat", *, higher: bool = True) -> StatDefinition:
    """Create a synced team stat."""
    return StatDefinitionFactory.create(
        key=key, higher_is_better=higher, source_field=key
    )


def _player_stat(key: str = "player.test_stat") -> StatDefinition:
    """Create a synced player stat."""
    return StatDefinitionFactory.create(
        key=key, entity="player", source_field=key, category="passing"
    )


def _teams(
    stat: StatDefinition, values: list[float], season: Season | None = None
) -> list[TeamSeason]:
    """Create one team season per value, named in order, with the stat set."""
    season = season or SeasonFactory.create(year=YEAR)
    teams = []
    for index, value in enumerate(values):
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=f"Team {index:02d}")
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=stat, value=value
        )
        teams.append(team_season)
    return teams


def _team_query(stat: StatDefinition, **overrides: object) -> LeaderboardQuery:
    """Build a team query for the test season, sorted by ``stat``."""
    fields: dict[str, object] = {
        "entity": "team",
        "season": YEAR,
        "sort_key": stat.key,
    }
    fields.update(overrides)
    return LeaderboardQuery(**fields)  # ty: ignore[invalid-argument-type]  # test helper builds kwargs dynamically


def _ranks(page: LeaderboardPage) -> list[int | None]:
    """Return the ranks in listed order."""
    return [row.rank for row in page.rows]


def test_ties_share_a_rank_and_leave_a_gap() -> None:
    """Standard competition ranking gives 1, 2, 2, 4."""
    stat = _stat()
    _teams(stat, [90, 80, 80, 70])
    page = run_leaderboard(_team_query(stat))
    assert _ranks(page) == [1, 2, 2, 4]
    assert [row.sort_value for row in page.rows] == [90, 80, 80, 70]


def test_default_direction_follows_higher_is_better() -> None:
    """A lower-is-better stat lists its smallest value first, as rank 1."""
    stat = _stat(higher=False)
    _teams(stat, [3, 1, 2])
    page = run_leaderboard(_team_query(stat))
    assert page.direction == "ascending"
    assert [row.sort_value for row in page.rows] == [1, 2, 3]
    assert _ranks(page) == [1, 2, 3]


def test_flipping_direction_keeps_ranks() -> None:
    """Reversing the order lists the worst first but does not renumber."""
    stat = _stat()
    _teams(stat, [10, 20, 30])
    page = run_leaderboard(_team_query(stat, direction="ascending"))
    assert page.direction == "ascending"
    assert [row.sort_value for row in page.rows] == [10, 20, 30]
    assert _ranks(page) == [3, 2, 1]


def test_percentile_runs_from_worst_to_best() -> None:
    """The best row is the 100th percentile and the worst is 0."""
    stat = _stat()
    _teams(stat, [10, 20, 30])
    page = run_leaderboard(_team_query(stat))
    assert [row.percentile for row in page.rows] == [100.0, 50.0, 0.0]


def test_percentile_honours_lower_is_better() -> None:
    """The smallest value of a lower-is-better stat is the 100th percentile."""
    stat = _stat(higher=False)
    _teams(stat, [1, 2, 3])
    page = run_leaderboard(_team_query(stat))
    assert [row.percentile for row in page.rows] == [100.0, 50.0, 0.0]


def test_single_row_cohort_is_the_best() -> None:
    """A lone entry has no one to compare with and counts as the 100th percentile."""
    stat = _stat()
    _teams(stat, [5])
    page = run_leaderboard(_team_query(stat))
    assert page.rows[0].percentile == 100.0
    assert page.total == 1


def test_ranks_cover_the_cohort_not_the_page() -> None:
    """The second page carries ranks 3 and 4, not 1 and 2."""
    stat = _stat()
    _teams(stat, [40, 30, 20, 10])
    page = run_leaderboard(_team_query(stat, page=2, page_size=2))
    assert _ranks(page) == [3, 4]
    assert page.total == 4
    assert page.num_pages == 2


def test_page_past_the_end_is_empty_with_a_total() -> None:
    """A page beyond the last returns no rows but still reports the total."""
    stat = _stat()
    _teams(stat, [1, 2, 3])
    page = run_leaderboard(_team_query(stat, page=9, page_size=2))
    assert page.rows == ()
    assert page.total == 3


def test_empty_season_returns_an_empty_page() -> None:
    """A season with no values gives no rows and one page."""
    stat = _stat()
    page = run_leaderboard(_team_query(stat))
    assert page.rows == ()
    assert page.total == 0
    assert page.num_pages == 1


def test_only_the_requested_season_is_ranked() -> None:
    """Values from other seasons do not join the cohort."""
    stat = _stat()
    _teams(stat, [1, 2], season=SeasonFactory.create(year=YEAR - 1))
    _teams(stat, [3], season=SeasonFactory.create(year=YEAR))
    page = run_leaderboard(_team_query(stat))
    assert [row.sort_value for row in page.rows] == [3]


def test_conference_and_division_filters_set_the_cohort() -> None:
    """Ranks are recomputed inside the filtered cohort."""
    stat = _stat()
    season = SeasonFactory.create(year=YEAR)
    sec, big_ten = ConferenceFactory.create(), ConferenceFactory.create()
    for conference, classification, value in (
        (sec, Classification.FBS, 90),
        (sec, Classification.FBS, 70),
        (big_ten, Classification.FBS, 80),
        (sec, Classification.FCS, 99),
    ):
        team_season = TeamSeasonFactory.create(
            season=season, conference=conference, classification=classification
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=stat, value=value
        )
    page = run_leaderboard(
        _team_query(
            stat,
            filters=LeaderboardFilters(
                conference_id=sec.pk, classification=Classification.FBS
            ),
        )
    )
    assert [(row.sort_value, row.rank) for row in page.rows] == [(90, 1), (70, 2)]
    assert page.rows[0].conference == sec.name


def test_team_row_names_the_school() -> None:
    """Team rows carry the school name for both name and team."""
    stat = _stat()
    _teams(stat, [1])
    row = run_leaderboard(_team_query(stat)).rows[0]
    assert row.name == row.team == "Team 00"
    assert row.position == ""


def test_columns_hold_every_requested_stat() -> None:
    """Each row maps the requested keys to values, with None for gaps."""
    sort_stat, other = _stat("team.a"), _stat("team.b")
    teams = _teams(sort_stat, [10, 20])
    TeamSeasonStatFactory.create(team_season=teams[1], stat_definition=other, value=7.5)
    page = run_leaderboard(_team_query(sort_stat, stat_keys=(other.key,)))
    assert [d.key for d in page.stats] == ["team.a", "team.b"]
    assert page.rows[0].values == {"team.a": 20, "team.b": 7.5}
    assert page.rows[1].values == {"team.a": 10, "team.b": None}


def test_derived_team_stat_can_be_shown() -> None:
    """A derived column is computed from the shown team's stored inputs."""
    sort_stat = _stat("team.total_yards")
    games = _stat("team.games")
    derived = StatDefinitionFactory.create(
        key="team.total_yards_per_game",
        is_derived=True,
        source_endpoint="",
        source_field="",
    )
    team_season = _teams(sort_stat, [4000])[0]
    TeamSeasonStatFactory.create(
        team_season=team_season, stat_definition=games, value=10
    )
    page = run_leaderboard(_team_query(sort_stat, stat_keys=(derived.key,)))
    assert page.rows[0].values[derived.key] == 400


def test_derived_stat_without_an_expression_is_rejected() -> None:
    """A derived stat with no SQL expression cannot be ranked."""
    derived = StatDefinitionFactory.create(
        key="team.not_an_expression",
        is_derived=True,
        source_endpoint="",
        source_field="",
    )
    with pytest.raises(InvalidLeaderboardQueryError, match="cannot be ranked"):
        run_leaderboard(_team_query(derived))


def _derived_definition(key: str, *, higher: bool = True) -> StatDefinition:
    """Create the definition row of a derived team stat."""
    return StatDefinitionFactory.create(
        key=key,
        higher_is_better=higher,
        is_derived=True,
        source_endpoint="",
        source_field="",
    )


def _team_with(season: Season, **values: float) -> TeamSeason:
    """Create a team season holding stored stats named ``team__<name>``."""
    team_season = TeamSeasonFactory.create(season=season)
    for name, value in values.items():
        key = "team." + name
        definition = StatDefinition.objects.filter(key=key).first() or _stat(key)
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=definition, value=value
        )
    return team_season


def test_derived_stat_is_ranked_in_sql() -> None:
    """A ratio-style derived stat ranks like a stored one, skipping gaps."""
    per_game = _derived_definition("team.total_yards_per_game")
    season = SeasonFactory.create(year=YEAR)
    slow = _team_with(season, total_yards=3000, games=10)
    fast = _team_with(season, total_yards=5000, games=10)
    _team_with(season, total_yards=9000)  # no games played: no value, not ranked
    _team_with(season, total_yards=9000, games=0)  # zero divisor: not ranked
    page = run_leaderboard(_team_query(per_game, stat_keys=("team.total_yards",)))
    assert [(r.entity_id, r.rank, r.sort_value) for r in page.rows] == [
        (fast.pk, 1, 500),
        (slow.pk, 2, 300),
    ]
    assert page.total == 2
    assert page.rows[0].values["team.total_yards_per_game"] == 500
    assert page.rows[0].percentile == 100.0


def test_derived_stat_honours_lower_is_better_and_filters() -> None:
    """Direction, filters and the qualifier all work on a derived cohort."""
    margin = _derived_definition("team.turnover_margin")
    lost = _derived_definition("team.takeaways", higher=False)
    season = SeasonFactory.create(year=YEAR)
    good = _team_with(
        season, interceptions=10, fumbles_recovered=5, turnovers_lost=2, plays=900
    )
    bad = _team_with(
        season, interceptions=1, fumbles_recovered=1, turnovers_lost=9, plays=100
    )
    page = run_leaderboard(_team_query(margin))
    assert [(r.entity_id, r.sort_value) for r in page.rows] == [
        (good.pk, 13),
        (bad.pk, -7),
    ]
    page = run_leaderboard(_team_query(lost))
    assert [r.entity_id for r in page.rows] == [bad.pk, good.pk]
    page = run_leaderboard(
        _team_query(
            margin, qualifier=QualifierFilter(stat_key="team.plays", minimum=500)
        )
    )
    assert [r.entity_id for r in page.rows] == [good.pk]
    page = run_leaderboard(
        _team_query(margin, filters=LeaderboardFilters(conference_id=-1))
    )
    assert page.rows == ()


def test_derived_query_count_is_constant(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """Ranking a derived stat still costs three queries."""
    per_game = _derived_definition("team.sacks_per_game")
    season = SeasonFactory.create(year=YEAR)
    for sacks in range(12):
        _team_with(season, sacks=sacks, games=12)
    with django_assert_num_queries(3):
        page = run_leaderboard(_team_query(per_game, page_size=10))
    assert len(page.rows) == 10


def test_sql_and_python_derivations_agree() -> None:
    """Every derived expression gives the same value in SQL and in Python."""
    season = SeasonFactory.create(year=YEAR)
    inputs = sorted({key for expr in EXPRESSIONS.values() for key in input_keys(expr)})
    stored = {
        key: float(7 + 3 * index)
        for index, key in enumerate(inputs)
        if key not in GAME_KEYS
    }
    team_season = _team_with(
        season, **{k.removeprefix("team."): v for k, v in stored.items()}
    )
    # Two counted games: 31-10 at home and 17-24 away, so 48 for, 34 against.
    won = GameFactory.create(
        season=season,
        home_team_season=team_season,
        home_points=31,
        away_points=10,
        completed=True,
    )
    lost = GameFactory.create(
        season=season,
        away_team_season=team_season,
        home_points=24,
        away_points=17,
        completed=True,
    )
    # Give each opponent one other game so schedule strength is defined: the
    # beaten team then beat a third team (1.0) and the winner lost to it (0.0).
    third = TeamSeasonFactory.create(season=season)
    GameFactory.create(
        season=season,
        home_team_season=won.away_team_season,
        away_team_season=third,
        home_points=10,
        away_points=0,
        completed=True,
    )
    GameFactory.create(
        season=season,
        home_team_season=lost.home_team_season,
        away_team_season=third,
        home_points=0,
        away_points=10,
        completed=True,
    )
    stored |= {
        GAMES_KEY: 2.0,
        POINTS_FOR_KEY: 48.0,
        POINTS_AGAINST_KEY: 34.0,
        WINS_KEY: 1.0,
        LOSSES_KEY: 1.0,
        WIN_CREDIT_KEY: 1.0,
        OPP_WIN_PCT_KEY: 0.5,
    }
    for key, expr in EXPRESSIONS.items():
        definition = _derived_definition(key)
        page = run_leaderboard(_team_query(definition))
        expected = evaluate(expr, stored)
        assert expected is not None
        # Game opponents are ranked too; look at the team that was set up.
        row = next(r for r in page.rows if r.entity_id == team_season.pk)
        assert row.sort_value == pytest.approx(expected)
        assert row.values[key] == pytest.approx(expected)


def test_qualifier_leaves_out_small_samples() -> None:
    """Entities below the sample minimum, or with no sample, are not ranked."""
    rate, sample = _stat("team.rate"), _stat("team.sample")
    teams = _teams(rate, [10, 20, 30])
    TeamSeasonStatFactory.create(
        team_season=teams[0], stat_definition=sample, value=100
    )
    TeamSeasonStatFactory.create(team_season=teams[1], stat_definition=sample, value=5)
    page = run_leaderboard(
        _team_query(rate, qualifier=QualifierFilter(stat_key=sample.key, minimum=50))
    )
    assert [row.sort_value for row in page.rows] == [10]
    assert page.total == 1


def test_player_leaderboard_filters_by_position() -> None:
    """Player rows carry position and team, and the position filter applies."""
    stat = _player_stat()
    season = SeasonFactory.create(year=YEAR)
    for name, position, value in (
        ("Quinn QB", "QB", 300),
        ("Rex RB", "RB", 500),
        ("Sam QB", "QB", 200),
    ):
        player_season = PlayerSeasonFactory.create(
            player=PlayerFactory.create(name=name),
            team_season__season=season,
            position=position,
        )
        PlayerSeasonStatFactory.create(
            player_season=player_season, stat_definition=stat, value=value
        )
    page = run_leaderboard(
        LeaderboardQuery(
            entity="player",
            season=YEAR,
            sort_key=stat.key,
            filters=LeaderboardFilters(position="QB"),
        )
    )
    assert [(r.name, r.rank, r.position) for r in page.rows] == [
        ("Quinn QB", 1, "QB"),
        ("Sam QB", 2, "QB"),
    ]
    assert page.rows[0].team


def test_player_qualifier_uses_the_player_season() -> None:
    """The qualifier looks at the same player season's sample stat."""
    rate, attempts = _player_stat("player.ypa"), _player_stat("player.attempts")
    season = SeasonFactory.create(year=YEAR)
    for value, sample in ((9.0, 150), (11.0, 20)):
        player_season = PlayerSeasonFactory.create(team_season__season=season)
        PlayerSeasonStatFactory.create(
            player_season=player_season, stat_definition=rate, value=value
        )
        PlayerSeasonStatFactory.create(
            player_season=player_season, stat_definition=attempts, value=sample
        )
    page = run_leaderboard(
        LeaderboardQuery(
            entity="player",
            season=YEAR,
            sort_key=rate.key,
            qualifier=QualifierFilter(stat_key=attempts.key, minimum=100),
        )
    )
    assert [row.sort_value for row in page.rows] == [9.0]


@pytest.mark.parametrize("size", [3, 30])
def test_query_count_is_constant_as_page_size_grows(
    size: int, django_assert_num_queries: DjangoAssertNumQueries
) -> None:
    """A page costs three queries whether it holds 3 rows or 30."""
    sort_stat, other = _stat("team.a"), _stat("team.b")
    teams = _teams(sort_stat, [float(n) for n in range(30)])
    for team_season in teams:
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=other, value=1
        )
    with django_assert_num_queries(3):
        page = run_leaderboard(
            _team_query(sort_stat, stat_keys=(other.key,), page_size=size)
        )
    assert len(page.rows) == size


def test_player_query_count_is_constant(
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    """Player leaderboards also stay at three queries."""
    stat = _player_stat()
    season = SeasonFactory.create(year=YEAR)
    for value in range(12):
        PlayerSeasonStatFactory.create(
            player_season=PlayerSeasonFactory.create(team_season__season=season),
            stat_definition=stat,
            value=value,
        )
    with django_assert_num_queries(3):
        page = run_leaderboard(
            LeaderboardQuery(
                entity="player", season=YEAR, sort_key=stat.key, page_size=10
            )
        )
    assert len(page.rows) == 10


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"sort_key": "team.nope"}, "Unknown stat"),
        ({"stat_keys": ("player.x",)}, "not a team stat"),
        ({"page": 0}, "Page must be"),
        ({"page_size": 0}, "Page size"),
        ({"page_size": MAX_PAGE_SIZE + 1}, "Page size"),
        ({"filters": LeaderboardFilters(position="QB")}, "positions"),
        ({"entity": "league"}, "Unknown entity"),
    ],
)
def test_invalid_requests_are_rejected(
    overrides: dict[str, object], message: str
) -> None:
    """Bad input raises a clear error before any ranking runs."""
    stat = _stat()
    _player_stat("player.x")
    with pytest.raises(InvalidLeaderboardQueryError, match=message):
        run_leaderboard(_team_query(stat, **overrides))


def _qualified_pair() -> tuple[StatDefinition, StatDefinition, list[TeamSeason]]:
    """Create four teams where only the 30 and 10 rows meet a sample of 50."""
    rate, sample = _stat("team.rate"), _stat("team.sample")
    teams = _teams(rate, [10, 20, 30, 40])
    for team_season, value in zip(teams, (100, 5, 60, 1), strict=True):
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=sample, value=value
        )
    return rate, sample, teams


def test_show_all_lists_unqualified_rows_unranked_after_ranked_ones() -> None:
    """Unqualified rows follow the ranked ones with no rank or percentile."""
    rate, sample, _ = _qualified_pair()
    page = run_leaderboard(
        _team_query(
            rate,
            qualifier=QualifierFilter(stat_key=sample.key, minimum=50),
            include_unqualified=True,
        )
    )
    assert [(r.sort_value, r.rank, r.qualified) for r in page.rows] == [
        (30, 1, True),
        (10, 2, True),
        (40, None, False),
        (20, None, False),
    ]
    assert [r.percentile for r in page.rows] == [100.0, 0.0, None, None]
    assert page.total == 4


def test_ranks_ignore_unqualified_rows_whatever_the_direction() -> None:
    """Qualified rows keep their ranks, and still come first, when re-sorted."""
    rate, sample, _ = _qualified_pair()
    page = run_leaderboard(
        _team_query(
            rate,
            qualifier=QualifierFilter(stat_key=sample.key, minimum=50),
            include_unqualified=True,
            direction="ascending",
        )
    )
    assert [(r.sort_value, r.rank) for r in page.rows] == [
        (10, 2),
        (30, 1),
        (20, None),
        (40, None),
    ]


def test_unqualified_rows_are_dropped_by_default() -> None:
    """Without the show-all flag the total counts only qualified rows."""
    rate, sample, _ = _qualified_pair()
    page = run_leaderboard(
        _team_query(rate, qualifier=QualifierFilter(stat_key=sample.key, minimum=50))
    )
    assert [r.qualified for r in page.rows] == [True, True]
    assert page.total == 2


def test_total_counts_a_page_past_the_end_with_a_qualifier() -> None:
    """A page past the end still reports how many rows qualify."""
    rate, sample, _ = _qualified_pair()
    page = run_leaderboard(
        _team_query(
            rate, qualifier=QualifierFilter(stat_key=sample.key, minimum=50), page=9
        )
    )
    assert page.rows == ()
    assert page.total == 2


def test_player_games_played_qualifier_counts_distinct_games() -> None:
    """player.games_played counts the games a player has box-score rows for."""
    rate, other = _player_stat("player.rate"), _player_stat("player.other")
    season = SeasonFactory.create(year=YEAR)
    games = [GameFactory.create(season=season) for _ in range(3)]
    for value, played in ((9.0, 3), (11.0, 1)):
        player_season = PlayerSeasonFactory.create(team_season__season=season)
        PlayerSeasonStatFactory.create(
            player_season=player_season, stat_definition=rate, value=value
        )
        for game in games[:played]:
            # Two stats in one game must still count as one game.
            for stat in (rate, other):
                PlayerGameStatFactory.create(
                    game=game, player_season=player_season, stat_definition=stat
                )
    page = run_leaderboard(
        LeaderboardQuery(
            entity="player",
            season=YEAR,
            sort_key=rate.key,
            qualifier=QualifierFilter(stat_key=PLAYER_GAMES_KEY, minimum=2),
        )
    )
    assert [row.sort_value for row in page.rows] == [9.0]


def test_games_played_qualifier_is_rejected_for_teams() -> None:
    """Only player leaderboards can qualify on player.games_played."""
    stat = _stat()
    _teams(stat, [1])
    with pytest.raises(InvalidLeaderboardQueryError, match="player stat"):
        run_leaderboard(
            _team_query(
                stat, qualifier=QualifierFilter(stat_key=PLAYER_GAMES_KEY, minimum=1)
            )
        )
