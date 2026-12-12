"""Tests for comparing two rankings: correlation, gaps, trajectory and access."""

from dataclasses import dataclass

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import RankingConfig, Visibility
from rankings.services.compare import biggest_gaps, build_comparison, rank_correlation
from rankings.services.manual import ManualRow, save_manual_ranking
from stats.models import Season, Team, TeamSeason
from stats.tests.factories import (
    PollEntryFactory,
    PollFactory,
    SeasonFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

NAMES = ("Alpha", "Bravo", "Charlie", "Delta", "Echo")


@dataclass(frozen=True, slots=True)
class World:
    """A season with five teams and polls for weeks 4 and 5."""

    season: Season
    teams: dict[str, Team]
    team_seasons: dict[str, TeamSeason]
    owner: User


@pytest.fixture
def world() -> World:
    """Create five teams and a poll release for weeks 4 and 5."""
    season = SeasonFactory.create(year=2033)
    teams = {n: TeamFactory.create(school=n) for n in NAMES}
    team_seasons = {
        n: TeamSeasonFactory.create(season=season, team=t) for n, t in teams.items()
    }
    for week in (4, 5):
        poll = PollFactory.create(season=season, week=week)
        for rank, name in enumerate(NAMES, start=1):
            PollEntryFactory.create(
                poll=poll, team_season=team_seasons[name], rank=rank
            )
    return World(season, teams, team_seasons, UserFactory.create())


def _manual(
    world: World, title: str, order: tuple[str, ...], owner: User | None = None
) -> RankingConfig:
    """Save a hand-ordered week 5 ranking listing ``order`` from first place."""
    config = RankingConfig(
        title=title,
        season=world.season,
        week_season_type="regular",
        week=5,
        visibility=Visibility.LINK_ONLY,
    )
    return save_manual_ranking(
        config, owner or world.owner, [ManualRow(team=world.teams[n]) for n in order]
    )


def _login(client: Client, user: User) -> Client:
    """Sign ``client`` in as ``user`` and return it."""
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_identical_orders_correlate_perfectly() -> None:
    """The same order gives 1 for both measures."""
    ranks = {1: 1, 2: 2, 3: 3, 4: 4}
    result = rank_correlation(ranks, ranks)
    assert (result.overlap, result.spearman, result.kendall) == (4, 1.0, 1.0)


def test_reversed_orders_correlate_negatively() -> None:
    """The reverse order gives -1 for both measures."""
    result = rank_correlation({1: 1, 2: 2, 3: 3, 4: 4}, {1: 4, 2: 3, 3: 2, 4: 1})
    assert result.spearman == -1.0
    assert result.kendall == -1.0


def test_known_correlation_values() -> None:
    """One swap in four teams: Spearman 0.8, Kendall 2/3 (5 concordant, 1 discordant)."""
    result = rank_correlation({1: 1, 2: 2, 3: 3, 4: 4}, {1: 2, 2: 1, 3: 3, 4: 4})
    assert result.spearman == pytest.approx(0.8)
    assert result.kendall == pytest.approx(4 / 6)


def test_partial_overlap_is_reranked_within_the_overlap() -> None:
    """A team only one side ranks is ignored and cannot shift the other places."""
    a = {1: 1, 2: 2, 3: 3, 99: 4}
    b = {1: 10, 2: 20, 3: 30}
    result = rank_correlation(a, b)
    assert result.overlap == 3
    assert result.spearman == 1.0
    assert result.kendall == 1.0


def test_too_little_overlap_has_no_correlation() -> None:
    """Fewer than two shared teams gives no value rather than a division by zero."""
    assert rank_correlation({1: 1}, {1: 1}).spearman is None
    assert rank_correlation({1: 1}, {2: 1}).kendall is None
    assert rank_correlation({1: 1}, {2: 1}).overlap == 0


def test_biggest_gaps_order_and_sign() -> None:
    """Gaps are sorted by size; positive means the second ranking has the team higher."""
    names = {1: "A", 2: "B", 3: "C"}
    gaps = biggest_gaps({1: 1, 2: 2, 3: 3}, {1: 3, 2: 2, 3: 1}, names, limit=2)
    assert [(g.team, g.difference) for g in gaps] == [("A", -2), ("C", 2)]


def test_build_comparison(world: World) -> None:
    """Two hand-ordered rankings compare, and the chart defaults to the top gap."""
    first = _manual(world, "First", ("Alpha", "Bravo", "Charlie"))
    second = _manual(world, "Second", ("Charlie", "Bravo", "Delta"))
    result = build_comparison(world.owner, first, second, trajectory=True)
    assert result.correlation.overlap == 2
    assert [g.team for g in result.gaps] == ["Charlie", "Bravo"]
    assert result.only_a == ((1, "Alpha"),)
    assert result.only_b == ((3, "Delta"),)
    assert result.chart is not None
    assert result.chart["reverse"] is True
    assert result.chart["labels"] == ["Week 4", "Week 5"]
    # A hand-ordered ranking has data only at its own week.
    assert result.chart["series"][0]["data"] == [None, 3]


def test_chart_waits_for_the_button(world: World) -> None:
    """Without the trajectory flag no chart is built, but the team choices are."""
    first = _manual(world, "First", ("Alpha", "Bravo"))
    result = build_comparison(world.owner, first, first)
    assert result.chart is None
    assert result.trajectory is None
    assert result.team_season_id is not None


def test_same_ranking_at_two_weeks(world: World) -> None:
    """A ranking can be compared with itself; the chart tells the two lines apart."""
    config = _manual(world, "Mine", ("Alpha", "Bravo"))
    result = build_comparison(world.owner, config, config, trajectory=True)
    assert result.correlation.spearman == 1.0
    assert result.chart is not None
    assert [s["label"] for s in result.chart["series"]] == ["Mine (A)", "Mine (B)"]


def test_different_seasons_are_refused(world: World) -> None:
    """Teams are matched per season, so rankings of two seasons cannot be compared."""
    first = _manual(world, "First", ("Alpha", "Bravo"))
    other = RankingConfig.objects.create(
        title="Other",
        owner=world.owner,
        season=SeasonFactory.create(year=2032),
        week_season_type="regular",
        week=5,
    )
    with pytest.raises(ValidationError):
        build_comparison(world.owner, first, other)


def test_hidden_ranking_is_refused_to_others(world: World) -> None:
    """A ranking hidden by staff cannot be compared by another member."""
    first = _manual(world, "First", ("Alpha", "Bravo"))
    second = _manual(world, "Second", ("Bravo", "Alpha"))
    RankingConfig.objects.filter(pk=second.pk).update(hidden_by_staff=True)
    second.refresh_from_db()
    with pytest.raises(PermissionDenied):
        build_comparison(UserFactory.create(), first, second)


def test_page_permissions(client: Client, world: World) -> None:
    """Anonymous visitors sign in; members open the page; hidden rankings are 403."""
    url = reverse("rankings:compare")
    assert client.get(url).status_code == 302
    first = _manual(world, "First", ("Alpha", "Bravo", "Charlie"))
    second = _manual(world, "Second", ("Charlie", "Bravo", "Alpha"))
    query = {"a": first.slug, "b": second.slug}
    page = _login(client, UserFactory.create()).get(url, query)
    assert page.status_code == 200
    content = page.content.decode()
    assert "Spearman" in content
    # The chart is slow, so it waits for the button.
    assert "compare-trajectory-data" not in content
    assert "Show trajectory" in content
    shown = client.get(url, {**query, "trajectory": "1"}).content.decode()
    assert "compare-trajectory-data" in shown
    RankingConfig.objects.filter(pk=second.pk).update(hidden_by_staff=True)
    assert client.get(url, query).status_code == 403
    assert (
        _login(Client(), UserFactory.create(staff=True)).get(url, query).status_code
        == 200
    )
    assert _login(Client(), world.owner).get(url, query).status_code == 200


def test_page_reports_unknown_link_name(client: Client, world: World) -> None:
    """A link name that names nothing is explained and does not fail."""
    first = _manual(world, "First", ("Alpha", "Bravo"))
    page = _login(client, UserFactory.create()).get(
        reverse("rankings:compare"), {"a": first.slug, "b": "nope"}
    )
    assert page.status_code == 200
    assert "ranking B" in page.content.decode()
