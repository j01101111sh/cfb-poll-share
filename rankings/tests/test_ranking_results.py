"""Tests for the results service: scoring, poll deltas and the week choice."""

import pytest
from django.core.cache import cache

from rankings.services.compute import resolve_season
from rankings.services.ranking_results import (
    PollDelta,
    build_results,
    choose_week,
    poll_weeks,
)
from rankings.tests.factories import RankingConfigFactory
from rankings.tests.support_results import SEASON, build_ranking
from stats.models import PollType, RatingSystem, SeasonType
from stats.tests.factories import (
    PollEntryFactory,
    PollFactory,
    SeasonFactory,
    TeamRatingFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


def _poll(
    poll_type: str, week: int, ranks: dict[object, int], **fields: object
) -> None:
    """Create a poll for the test season with the given team season ranks."""
    poll = PollFactory.create(
        season_id=SEASON, poll_type=poll_type, week=week, **fields
    )
    for team_season, rank in ranks.items():
        PollEntryFactory.create(poll=poll, team_season=team_season, rank=rank)


def test_ranks_teams_by_composite_score() -> None:
    """The best team on both stats is first and contributions sum to the score."""
    fixture = build_ranking()
    results = build_results(fixture.config)
    assert [row.team for row in results.rows] == ["Alpha", "Bravo", "Charlie"]
    assert [row.rank for row in results.rows] == [1, 2, 3]
    top = results.rows[0]
    assert top.composite == pytest.approx(sum(top.contributions.values()))
    assert set(top.contributions) == {"team.pts_test", "team.allowed_test"}
    assert results.max_contribution > 0


def test_lower_is_better_stat_rewards_low_values() -> None:
    """Allowing the fewest points gives the biggest positive contribution."""
    fixture = build_ranking()
    rows = {row.team: row for row in build_results(fixture.config).rows}
    assert rows["Alpha"].contributions["team.allowed_test"] > 0
    assert rows["Charlie"].contributions["team.allowed_test"] < 0


def test_deltas_up_down_same_and_not_ranked() -> None:
    """A delta is poll rank minus own rank, and NR when the poll skips the team."""
    fixture = build_ranking()
    teams = fixture.teams
    _poll(PollType.AP, 5, {teams["Alpha"]: 4, teams["Bravo"]: 1, teams["Charlie"]: 3})
    # Charlie is third for us and third in the poll; Alpha is first vs fourth.
    rows = {row.team: row for row in build_results(fixture.config).rows}
    assert rows["Alpha"].deltas["ap"] == PollDelta(kind="up", poll_rank=4, amount=3)
    assert rows["Alpha"].deltas["ap"].text == "▲3"
    assert rows["Bravo"].deltas["ap"] == PollDelta(kind="down", poll_rank=1, amount=-1)
    assert rows["Bravo"].deltas["ap"].text == "▼1"
    assert rows["Charlie"].deltas["ap"].kind == "same"
    assert rows["Charlie"].deltas["ap"].text == "="


def test_team_missing_from_a_released_poll_is_nr() -> None:
    """A team the poll did not rank is NR; an unreleased poll shows a dash."""
    fixture = build_ranking()
    _poll(PollType.COACHES, 5, {fixture.teams["Alpha"]: 2})
    results = build_results(fixture.config)
    rows = {row.team: row for row in results.rows}
    assert rows["Bravo"].deltas["coaches"].text == "NR"
    assert rows["Bravo"].deltas["cfp"].text == "—"
    released = {c.poll_type: c.released for c in results.poll_columns}
    assert released == {"ap": False, "coaches": True, "cfp": False}


def test_weeks_are_ordered_and_name_their_polls() -> None:
    """Regular weeks come first, then postseason; each names the polls out."""
    build_ranking()
    _poll(PollType.AP, 2, {})
    _poll(PollType.COACHES, 2, {})
    _poll(PollType.CFP, 1, {}, season_type=SeasonType.POSTSEASON)
    _poll(PollType.AP, 10, {})
    weeks = poll_weeks(SEASON)
    assert [w.key for w in weeks] == ["regular-2", "regular-10", "postseason-1"]
    assert weeks[0].poll_names == ("AP Top 25", "Coaches Poll")
    assert weeks[2].label == "Postseason 1"


def test_choose_week_defaults_to_latest() -> None:
    """An unknown or empty week falls back to the latest release."""
    build_ranking()
    _poll(PollType.AP, 1, {})
    _poll(PollType.AP, 2, {})
    weeks = poll_weeks(SEASON)
    chosen = choose_week(weeks, "regular-1")
    assert chosen is not None
    assert chosen.week == 1
    latest = choose_week(weeks, "nonsense")
    assert latest is not None
    assert latest.week == 2
    assert choose_week((), "regular-1") is None


def test_no_polls_still_ranks() -> None:
    """Without polls every delta is a dash and the ranking still shows."""
    fixture = build_ranking()
    results = build_results(fixture.config)
    assert results.selected_week is None
    assert len(results.rows) == 3
    assert {d.kind for row in results.rows for d in row.deltas.values()} == {"no_poll"}


def test_ranking_without_components_is_empty() -> None:
    """A config with no stats ranks nobody instead of raising."""
    SeasonFactory.create(year=SEASON)
    config = RankingConfigFactory.create(season_id=SEASON)
    results = build_results(config)
    assert results.rows == ()
    assert results.components == ()


def test_only_the_cohort_is_ranked() -> None:
    """FBS rankings leave out FCS teams, and excluded teams are counted."""
    fixture = build_ranking()
    TeamSeasonFactory.create(season_id=SEASON, classification="fcs")
    # An FBS team with only one of the two stats is dropped by the exclude policy.
    partial = TeamSeasonFactory.create(season_id=SEASON)
    TeamSeasonStatFactory.create(
        team_season=partial, stat_definition=fixture.points, value=25
    )
    results = build_results(fixture.config)
    assert [row.team for row in results.rows] == ["Alpha", "Bravo", "Charlie"]
    assert results.excluded_count == 1


def test_blank_season_means_current(monkeypatch: pytest.MonkeyPatch) -> None:
    """A ranking with no season follows the current season."""
    monkeypatch.setattr("rankings.services.compute.current_season", lambda: 2044)
    assert resolve_season(RankingConfigFactory.build(season=None)) == 2044
    assert resolve_season(RankingConfigFactory.build(season_id=2030)) == 2030


def test_ratings_show_value_rank_and_delta_beside_the_ranking() -> None:
    """A rating is ranked by value and compared with the ranking's own rank."""
    fixture = build_ranking()
    teams = fixture.teams
    _poll(PollType.AP, 5, {})
    # FPI rates Charlie best and leaves Bravo unrated; Alpha is second.
    for team, value in ((teams["Charlie"], 30.0), (teams["Alpha"], 12.5)):
        TeamRatingFactory.create(
            season_id=SEASON,
            team_season=team,
            system=RatingSystem.FPI,
            week=5,
            value=value,
        )
    results = build_results(fixture.config)
    assert [(c.system, c.name, c.week_label) for c in results.rating_columns] == [
        ("fpi", "FPI", "Week 5")
    ]
    rows = {row.team: row for row in results.rows}
    alpha = rows["Alpha"].ratings["fpi"]
    assert (alpha.rank, alpha.value) == (2, 12.5)
    assert alpha.delta == PollDelta("up", 2, 1, "FPI")
    assert alpha.delta.description == "1 places above FPI's #2"
    assert rows["Charlie"].ratings["fpi"].delta.text == "▼2"
    assert rows["Bravo"].ratings["fpi"].delta.text == "NR"
    assert rows["Bravo"].ratings["fpi"].value is None


def test_ratings_use_the_snapshot_known_by_the_chosen_poll_week() -> None:
    """A later snapshot never shows beside an earlier poll week."""
    fixture = build_ranking()
    _poll(PollType.AP, 2, {})
    _poll(PollType.AP, 6, {})
    team = fixture.teams["Alpha"]
    TeamRatingFactory.create(season_id=SEASON, team_season=team, week=4, value=1.0)
    early = build_results(fixture.config, "regular-2")
    assert early.rating_columns == ()
    later = build_results(fixture.config, "regular-6")
    assert [c.week_label for c in later.rating_columns] == ["Week 4"]


def test_no_ratings_means_no_rating_columns() -> None:
    """A season with polls but no stored ratings shows nothing extra."""
    fixture = build_ranking()
    _poll(PollType.AP, 5, {})
    results = build_results(fixture.config)
    assert results.rating_columns == ()
    assert all(row.ratings == {} for row in results.rows)
