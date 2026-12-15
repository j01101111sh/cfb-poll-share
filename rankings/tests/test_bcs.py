"""Tests for the BCS-style composite and its comparison page."""

from dataclasses import dataclass

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import RankingConfig, Visibility
from rankings.services.bcs import build_bcs, computer_share, share
from rankings.services.bcs_comparison import build_comparison, delta_text
from rankings.services.manual import ManualRow, save_manual_ranking
from rankings.services.ranking_results import poll_weeks
from stats.models import PollType, RatingSystem, Season, Team, TeamSeason
from stats.tests.factories import (
    PollEntryFactory,
    PollFactory,
    SeasonFactory,
    TeamFactory,
    TeamRatingFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

NAMES = ("Alpha", "Bravo", "Charlie", "Delta", "Echo")


@dataclass(frozen=True, slots=True)
class World:
    """A season with five teams, week 5 polls and an SP+ snapshot."""

    season: Season
    teams: dict[str, Team]
    team_seasons: dict[str, TeamSeason]
    owner: User


def _polls(world: World, week: int, poll_type: str, order: tuple[str, ...]) -> None:
    """Store a poll release listing ``order`` from first place."""
    poll = PollFactory.create(season=world.season, week=week, poll_type=poll_type)
    for rank, name in enumerate(order, start=1):
        PollEntryFactory.create(
            poll=poll, team_season=world.team_seasons[name], rank=rank
        )


def _sp(world: World, week: int, values: tuple[float, ...]) -> None:
    """Store an SP+ snapshot with one value per team, in ``NAMES`` order."""
    for value, name in zip(values, NAMES, strict=True):
        TeamRatingFactory.create(
            season=world.season,
            week=week,
            system=RatingSystem.SP,
            team_season=world.team_seasons[name],
            value=value,
        )


@pytest.fixture
def world() -> World:
    """AP: A B C D. Coaches: B A E C. SP+ ranks: A B C D E."""
    season = SeasonFactory.create(year=2032)
    teams = {n: TeamFactory.create(school=n) for n in NAMES}
    team_seasons = {
        n: TeamSeasonFactory.create(season=season, team=t) for n, t in teams.items()
    }
    built = World(season, teams, team_seasons, UserFactory.create())
    _polls(built, 5, PollType.AP, ("Alpha", "Bravo", "Charlie", "Delta"))
    _polls(built, 5, PollType.COACHES, ("Bravo", "Alpha", "Echo", "Charlie"))
    _sp(built, 5, (40.0, 30.0, 20.0, 10.0, 5.0))
    return built


def _login(client: Client, user: User) -> Client:
    """Sign ``client`` in as ``user`` and return it."""
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_share_is_rank_points_over_the_maximum() -> None:
    """First is 1, 25th is 0.04, and unranked or lower is 0."""
    assert share(1) == 1.0
    assert share(25) == pytest.approx(0.04)
    assert share(26) == 0.0
    assert share(None) == 0.0


def test_computer_share_trims_best_and_worst_from_four_systems() -> None:
    """With four systems the best and worst are dropped; with fewer all count."""
    assert computer_share([1, 2, 3]) == pytest.approx((1 + 0.96 + 0.92) / 3)
    assert computer_share([1, 2, 3, None]) == pytest.approx((0.96 + 0.92) / 2)


def test_build_bcs_orders_by_average_share(world: World) -> None:
    """Scores average the three shares; a tie goes to the better poll rank."""
    result = build_bcs(world.season.year, "regular", 5)
    assert [r.team for r in result.rows] == [
        "Alpha",
        "Bravo",
        "Charlie",
        "Echo",
        "Delta",
    ]
    assert [r.rank for r in result.rows] == [1, 2, 3, 4, 5]
    assert result.rows[0].score == pytest.approx((1 + 0.96 + 1) / 3)
    # Delta is unranked by Coaches, so that component scores 0 rather than leaves out.
    delta = result.rows[4]
    assert delta.coaches_share == 0.0
    assert delta.coaches_rank is None
    assert result.notes == ()


def test_missing_component_is_left_out_and_named(world: World) -> None:
    """A week with no Coaches release averages the other components and says so."""
    _polls(world, 4, PollType.AP, ("Bravo", "Alpha"))
    result = build_bcs(world.season.year, "regular", 4)
    assert result.components == ("AP Top 25",)
    assert any("Coaches Poll has no release" in note for note in result.notes)
    assert any("No computer ratings" in note for note in result.notes)
    assert [r.team for r in result.rows] == ["Bravo", "Alpha"]
    assert result.rows[0].score == pytest.approx(1.0)


def test_empty_week_gives_no_rows(world: World) -> None:
    """Nothing stored for a week means no rows and no crash."""
    result = build_bcs(world.season.year, "regular", 1)
    assert result.rows == ()
    assert result.components == ()


def test_no_lookahead(world: World) -> None:
    """Polls and ratings released for a later week never reach an earlier week."""
    before = build_bcs(world.season.year, "regular", 5)
    _polls(world, 6, PollType.AP, ("Echo", "Delta", "Charlie", "Bravo", "Alpha"))
    _polls(world, 6, PollType.COACHES, ("Echo", "Delta", "Charlie", "Bravo", "Alpha"))
    _sp(world, 6, (1.0, 2.0, 3.0, 4.0, 50.0))
    assert build_bcs(world.season.year, "regular", 5) == before
    later = build_bcs(world.season.year, "regular", 6)
    assert later.rows[0].team == "Echo"


def _our_ranking(world: World, **fields: object) -> RankingConfig:
    """Return a hand-ordered week 5 ranking: Delta, Charlie, Bravo, Alpha."""
    config = RankingConfig(
        title="Mine",
        season=world.season,
        week_season_type="regular",
        week=5,
        visibility=Visibility.LINK_ONLY,
        **fields,
    )
    return save_manual_ranking(
        config,
        world.owner,
        [
            ManualRow(team=world.teams[n])
            for n in ("Delta", "Charlie", "Bravo", "Alpha")
        ],
    )


def test_comparison_deltas(world: World) -> None:
    """Deltas are the other order's rank minus the BCS-style rank."""
    ranking = _our_ranking(world)
    week = poll_weeks(world.season.year)[-1]
    comparison = build_comparison(world.owner, world.season.year, week, ranking)
    by_team = {r.team: r for r in comparison.rows}
    # BCS: Alpha 1, Bravo 2, Charlie 3, Echo 4, Delta 5. Ours: Delta 1 ... Alpha 4.
    assert by_team["Alpha"].our_rank == 4
    assert by_team["Alpha"].our_delta == -3
    assert by_team["Delta"].our_delta == 4
    assert by_team["Echo"].our_rank is None
    assert by_team["Echo"].our_delta is None
    # The final AP poll is week 5 here: Alpha 1, Echo unranked.
    assert by_team["Alpha"].final_delta == 0
    assert by_team["Echo"].final_rank is None
    assert comparison.only_ours == ()
    assert comparison.final_label == "Final AP (Week 5)"


def test_comparison_without_ranking(world: World) -> None:
    """With no ranking chosen there are no deltas against one."""
    week = poll_weeks(world.season.year)[-1]
    comparison = build_comparison(world.owner, world.season.year, week)
    assert all(r.our_rank is None for r in comparison.rows)


def test_comparison_rejects_other_season_or_week(world: World) -> None:
    """A ranking for another season or hand-ordered for another week is refused."""
    week = poll_weeks(world.season.year)[-1]
    other = RankingConfig.objects.create(
        title="Other season",
        owner=world.owner,
        season=SeasonFactory.create(year=2031),
        week_season_type="regular",
        week=5,
    )
    with pytest.raises(ValidationError):
        build_comparison(world.owner, world.season.year, week, other)
    _polls(world, 6, PollType.AP, ("Alpha",))
    ranking = _our_ranking(world)
    later = poll_weeks(world.season.year)[-1]
    assert later.week == 6
    with pytest.raises(ValidationError):
        build_comparison(world.owner, world.season.year, later, ranking)


def test_comparison_refuses_a_hidden_ranking(world: World) -> None:
    """A ranking hidden by staff cannot be compared by another member."""
    ranking = _our_ranking(world)
    RankingConfig.objects.filter(pk=ranking.pk).update(hidden_by_staff=True)
    ranking.refresh_from_db()
    week = poll_weeks(world.season.year)[-1]
    with pytest.raises(PermissionDenied):
        build_comparison(UserFactory.create(), world.season.year, week, ranking)


def test_delta_text() -> None:
    """Deltas read as arrows, an equals sign or a dash."""
    assert [delta_text(d) for d in (3, -2, 0, None)] == ["▲3", "▼2", "=", "—"]


def test_page_permissions(client: Client, world: World) -> None:
    """Anonymous visitors sign in; members, staff and the owner open the page."""
    url = reverse("rankings:bcs")
    assert client.get(url).status_code == 302
    member = UserFactory.create()
    page = _login(client, member).get(url)
    assert page.status_code == 200
    content = page.content.decode()
    assert "not</strong> the official BCS standings" in content
    assert "Alpha" in content
    ranking = _our_ranking(world)
    RankingConfig.objects.filter(pk=ranking.pk).update(hidden_by_staff=True)
    hidden = f"{url}?ranking={ranking.slug}"
    assert client.get(hidden).status_code == 403
    assert (
        _login(Client(), UserFactory.create(staff=True)).get(hidden).status_code == 200
    )
    assert _login(Client(), world.owner).get(hidden).status_code == 200


def test_page_explains_a_mismatched_ranking(client: Client, world: World) -> None:
    """A ranking for another week shows a message and still shows the BCS-style order."""
    ranking = _our_ranking(world)
    _polls(world, 6, PollType.AP, ("Alpha",))
    page = _login(client, UserFactory.create()).get(
        reverse("rankings:bcs"), {"ranking": ranking.slug, "week": "regular-6"}
    )
    assert page.status_code == 200
    assert "hand-ordered for a different week" in page.content.decode()


def test_page_with_no_polls(client: Client) -> None:
    """With nothing synced the page says so instead of failing."""
    page = _login(client, UserFactory.create()).get(reverse("rankings:bcs"))
    assert page.status_code == 200
    assert "No polls stored yet" in page.content.decode()


def test_season_picker_lists_each_season_once(client: Client, world: World) -> None:
    """Several poll releases in one season give a single season choice (#635)."""
    _polls(world, 6, PollType.AP, ("Alpha",))
    page = _login(client, UserFactory.create()).get(reverse("rankings:bcs"))
    assert page.context["seasons"] == [world.season.year]
