"""Tests for the Group Poll: ballots, snapshots, movement, posts and permissions."""

from dataclasses import dataclass

import pytest
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import (
    Ballot,
    GroupPollRelease,
    RankingConfig,
    Visibility,
)
from rankings.schedules import RECURRING_JOBS
from rankings.services.group_poll import (
    designate_ballot,
    publish_due_releases,
    publish_release,
)
from rankings.services.group_poll_page import (
    build_page,
    discord_table,
    find_release,
    movement,
    reddit_table,
)
from rankings.services.manual import ManualRow, save_manual_ranking
from stats.models import Season, Team
from stats.tests.factories import (
    PollEntryFactory,
    PollFactory,
    SeasonFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

NAMES = ("Alpha", "Bravo", "Charlie", "Delta")


@dataclass(frozen=True, slots=True)
class World:
    """A season with four teams and a poll stored for weeks 5 and 6."""

    season: Season
    teams: dict[str, Team]


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    """Start every test with an empty results cache."""
    cache.clear()


@pytest.fixture
def world() -> World:
    """Create the season, teams and an AP poll for weeks 5 and 6."""
    season = SeasonFactory.create(year=2032)
    teams = {n: TeamFactory.create(school=n) for n in NAMES}
    seasons = {
        n: TeamSeasonFactory.create(season=season, team=t) for n, t in teams.items()
    }
    for week in (5, 6):
        poll = PollFactory.create(season=season, week=week)
        for rank, name in enumerate(NAMES, start=1):
            PollEntryFactory.create(
                poll=poll,
                team_season=seasons[name],
                rank=rank,
            )
    return World(season=season, teams=teams)


def _ranking(
    world: World, owner: User, order: tuple[str, ...], week: int = 5
) -> RankingConfig:
    """Return a saved hand-ordered ranking of ``order`` for ``week``."""
    return save_manual_ranking(
        RankingConfig(
            title=f"{owner.username} week {week}",
            season=world.season,
            week_season_type="regular",
            week=week,
            visibility=Visibility.LINK_ONLY,
        ),
        owner,
        [ManualRow(team=world.teams[n]) for n in order],
    )


def _vote(world: World, order: tuple[str, ...], week: int = 5) -> User:
    """Create a member whose ballot is a ranking of ``order`` for ``week``."""
    user = UserFactory.create()
    designate_ballot(user, world.season.pk, _ranking(world, user, order, week))
    return user


def _places(release: GroupPollRelease) -> list[tuple[str, int]]:
    """Return ``(school, points)`` in poll order."""
    return [
        (e.team_season.team.school, e.points)
        for e in release.entries.select_related("team_season__team")
    ]


def _login(client: Client, user: User) -> Client:
    """Sign ``client`` in as ``user``."""
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_poll_adds_ballot_points(world: World) -> None:
    """Two ballots are summed with the 25-to-1 ladder."""
    _vote(world, ("Alpha", "Bravo", "Charlie"))
    _vote(world, ("Bravo", "Alpha", "Delta"))
    release = publish_release(world.season.pk, "regular", 5)
    assert release is not None
    # Alpha 25+24, Bravo 24+25 (tie: both one first, two ballots, name), Charlie 23, Delta 23.
    assert _places(release) == [
        ("Alpha", 49),
        ("Bravo", 49),
        ("Charlie", 23),
        ("Delta", 23),
    ]
    alpha = release.entries.get(rank=1)
    assert (alpha.first_place_votes, alpha.voters, alpha.high, alpha.low) == (
        1,
        2,
        1,
        2,
    )
    assert release.ballots.count() == 2


def test_movement_and_new_teams(world: World) -> None:
    """Week 6 shows moves against week 5 and NEW for a team that was not in the top 25."""
    _vote(world, ("Alpha", "Bravo"), week=5)
    first = publish_release(world.season.pk, "regular", 5)
    assert first is not None
    # Weekly ballots: a ranking for week 6 by the same member would need a new ranking.
    user = User.objects.get(ballots__season=world.season)
    designate_ballot(
        user, world.season.pk, _ranking(world, user, ("Bravo", "Alpha", "Delta"), 6)
    )
    second = publish_release(world.season.pk, "regular", 6)
    assert second is not None
    by_team = {
        e.team_season.team.school: e
        for e in second.entries.select_related("team_season__team")
    }
    assert by_team["Bravo"].previous_rank == 2
    assert by_team["Delta"].previous_rank is None
    assert movement(1, 2, True) == ("+1", "up 1 from 2")
    assert movement(3, 1, True) == ("-2", "down 2 from 1")
    assert movement(2, 2, True)[0] == "="
    assert movement(2, None, True)[0] == "NEW"
    assert movement(2, None, False)[0] == "—"


def test_release_is_a_snapshot(world: World) -> None:
    """Editing, switching or deleting a ranking afterwards leaves a past poll alone."""
    user = _vote(world, ("Alpha", "Bravo"))
    release = publish_release(world.season.pk, "regular", 5)
    assert release is not None
    before = _places(release)
    ballot = Ballot.objects.get(voter=user)
    ranking = ballot.ranking
    assert ranking is not None
    save_manual_ranking(ranking, user, [ManualRow(team=world.teams["Delta"])])
    ranking.delete()
    user.delete()
    again = publish_release(world.season.pk, "regular", 5)
    assert again == release
    assert _places(release) == before
    stored = release.ballots.get()
    assert stored.voter is None
    assert stored.voter_name
    assert stored.picks.count() == 2


def test_hand_ordered_ranking_votes_only_in_its_week(world: World) -> None:
    """A week 5 hand-ordered ballot abstains from week 6, so no week 6 poll is built."""
    _vote(world, ("Alpha", "Bravo"), week=5)
    assert publish_release(world.season.pk, "regular", 6) is None


def test_hidden_ranking_does_not_vote(world: World) -> None:
    """Staff hiding a ranking removes it from the poll."""
    user = _vote(world, ("Alpha",))
    ballot = Ballot.objects.get(voter=user)
    assert ballot.ranking is not None
    ballot.ranking.hidden_by_staff = True
    ballot.ranking.save()
    assert publish_release(world.season.pk, "regular", 5) is None


def test_unknown_week_and_no_ballots_build_nothing(world: World) -> None:
    """No ballots, or a week with no stored poll, gives no release."""
    assert publish_release(world.season.pk, "regular", 5) is None
    _vote(world, ("Alpha",))
    assert publish_release(world.season.pk, "regular", 9) is None
    assert GroupPollRelease.objects.count() == 0


def test_designation_rules(world: World) -> None:
    """Only the owner may designate, for the ranking's own season, one per season."""
    owner = UserFactory.create()
    other = UserFactory.create()
    ranking = _ranking(world, owner, ("Alpha",))
    with pytest.raises(PermissionDenied):
        designate_ballot(other, world.season.pk, ranking)
    other_season = SeasonFactory.create(year=2031)
    with pytest.raises(ValidationError):
        designate_ballot(owner, other_season.pk, ranking)
    designate_ballot(owner, world.season.pk, ranking)
    second = _ranking(world, owner, ("Bravo",))
    designate_ballot(owner, world.season.pk, second)
    assert Ballot.objects.get(voter=owner).ranking == second
    designate_ballot(owner, world.season.pk, None)
    assert not Ballot.objects.filter(voter=owner).exists()


def test_sweep_builds_newest_week_once(world: World) -> None:
    """The sweep builds only the newest poll week, and not again."""
    _vote(world, ("Alpha", "Bravo"), week=6)
    created = publish_due_releases()
    assert [r.key for r in created] == ["regular-6"]
    assert publish_due_releases() == []
    assert GroupPollRelease.objects.count() == 1


def test_sweep_is_scheduled_hourly() -> None:
    """The recurring job is declared."""
    assert [job.name for job in RECURRING_JOBS] == ["rankings.publish_group_poll"]


def test_posts_escape_and_keep_to_the_poll(world: World) -> None:
    """Reddit gets a Markdown table, Discord a code block, both escaped."""
    team = TeamFactory.create(school="Evil `team` _x_ @everyone")
    TeamSeasonFactory.create(season=world.season, team=team)
    world.teams["Evil"] = team
    _vote(world, ("Evil", "Alpha"))
    release = publish_release(world.season.pk, "regular", 5)
    assert release is not None
    page = build_page(release)
    reddit = reddit_table(page, "Group Poll")
    assert "| Rank | Team | Points |" in reddit
    assert "\\_x\\_" in reddit
    discord = discord_table(page, "Group Poll")
    assert discord.count("```") == 2
    assert "@everyone" not in discord


def test_find_release_defaults_to_newest(world: World) -> None:
    """With no or unknown parameters the newest release is chosen."""
    assert find_release("", "") is None
    _vote(world, ("Alpha",), week=5)
    first = publish_release(world.season.pk, "regular", 5)
    assert find_release("", "") == first
    assert find_release("1999", "regular-9") == first


def test_views_require_sign_in(client: Client) -> None:
    """Anonymous visitors are sent to sign in."""
    for path in ("/group-poll/", "/group-poll/ballot/", "/group-poll/post/"):
        assert client.get(path).status_code == 302


def test_poll_page_and_posts(client: Client, world: World) -> None:
    """A member sees the poll, the post page and a download."""
    _vote(world, ("Alpha", "Bravo"))
    publish_release(world.season.pk, "regular", 5)
    viewer = UserFactory.create()
    _login(client, viewer)
    page = client.get("/group-poll/")
    assert page.status_code == 200
    assert b"Alpha" in page.content
    for kind in ("reddit", "discord"):
        shown = client.get(f"/group-poll/post/?kind={kind}")
        assert shown.status_code == 200
        download = client.get(f"/group-poll/post/?kind={kind}&download=1")
        assert download.status_code == 200
        assert "attachment" in download["Content-Disposition"]
        assert b"Alpha" in download.content


def test_empty_poll_page_and_post_404(client: Client) -> None:
    """With no release the page explains and the post page is a 404."""
    _login(client, UserFactory.create())
    assert client.get("/group-poll/").status_code == 200
    assert client.get("/group-poll/post/").status_code == 404


def test_ballot_page_permissions(client: Client, world: World) -> None:
    """Members set their own ballot; another's ranking is 403; staff get no extra rights."""
    owner = UserFactory.create()
    ranking = _ranking(world, owner, ("Alpha",))
    year = world.season.pk
    _login(client, owner)
    assert client.get(f"/group-poll/ballot/?season={year}").status_code == 200
    saved = client.post(
        "/group-poll/ballot/", {"season": year, "ranking": ranking.slug}
    )
    assert saved.status_code == 302
    assert Ballot.objects.get(voter=owner).ranking == ranking
    for other in (UserFactory.create(), UserFactory.create(staff=True)):
        other_client = _login(Client(), other)
        denied = other_client.post(
            "/group-poll/ballot/", {"season": year, "ranking": ranking.slug}
        )
        assert denied.status_code == 403
        assert not Ballot.objects.filter(voter=other).exists()
    cleared = client.post("/group-poll/ballot/", {"season": year, "ranking": ""})
    assert cleared.status_code == 302
    assert not Ballot.objects.filter(voter=owner).exists()
    anonymous = Client().post("/group-poll/ballot/", {"season": year, "ranking": ""})
    assert anonymous.status_code == 302
    assert "login" in anonymous["Location"] or "sign" in anonymous["Location"]
