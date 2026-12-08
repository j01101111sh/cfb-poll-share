"""Tests for consensus rankings: sources, snapshots, visibility and permissions."""

from dataclasses import dataclass

import pytest
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.services.classify import make_predictive
from rankings.models import (
    CombineMethod,
    RankingConfig,
    UnrankedRule,
    Visibility,
)
from rankings.services.consensus import (
    SourceRow,
    effective_visibility,
    parse_source_rows,
    recompute,
    save_consensus,
    source_choices,
)
from rankings.services.forking import fork_ranking
from rankings.services.manual import ManualRow, save_manual_ranking
from rankings.services.ranking_results import build_results
from stats.models import PollEntry, PollType, RatingSystem, Season, Team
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
    """A season with five teams, two week 5 polls, an SP+ snapshot and a ranking."""

    season: Season
    teams: dict[str, Team]
    owner: User
    ranking: RankingConfig


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    """Rankings with the same recipe share cached results, so start clean."""
    cache.clear()


def _login(client: Client, user: User) -> Client:
    """Sign ``client`` in as ``user`` and return it."""
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


@pytest.fixture
def world() -> World:
    """AP: Alpha to Delta. Coaches: Bravo, Alpha, Echo, Charlie. SP+: Echo first."""
    season = SeasonFactory.create(year=2031)
    teams = {n: TeamFactory.create(school=n) for n in NAMES}
    seasons = {
        n: TeamSeasonFactory.create(season=season, team=t) for n, t in teams.items()
    }
    ap = PollFactory.create(season=season, week=5, poll_type=PollType.AP)
    for rank, name in enumerate(NAMES[:4], start=1):
        PollEntryFactory.create(poll=ap, team_season=seasons[name], rank=rank)
    coaches = PollFactory.create(season=season, week=5, poll_type=PollType.COACHES)
    for rank, name in enumerate(("Bravo", "Alpha", "Echo", "Charlie"), start=1):
        PollEntryFactory.create(poll=coaches, team_season=seasons[name], rank=rank)
    for value, name in zip((10, 20, 5, 1, 30), NAMES, strict=True):
        TeamRatingFactory.create(
            season=season,
            week=5,
            system=RatingSystem.SP,
            team_season=seasons[name],
            value=float(value),
        )
    owner = UserFactory.create()
    ranking = save_manual_ranking(
        RankingConfig(
            title="Mine",
            season=season,
            week_season_type="regular",
            week=5,
            visibility=Visibility.LINK_ONLY,
        ),
        owner,
        [ManualRow(team=teams[n]) for n in ("Delta", "Charlie", "Bravo", "Alpha")],
    )
    return World(season=season, teams=teams, owner=owner, ranking=ranking)


def _config(world: World, **fields: object) -> RankingConfig:
    """Return an unsaved consensus config for week 5."""
    values: dict[str, object] = {
        "title": "Consensus",
        "season": world.season,
        "week_season_type": "regular",
        "week": 5,
        "combine_method": CombineMethod.AVERAGE_RANK,
        "visibility": Visibility.LINK_ONLY,
    }
    return RankingConfig(**(values | fields))


def _rows(*tokens: str) -> list[SourceRow]:
    """Return source rows with weight 1 for ``tokens``."""
    return parse_source_rows(tokens, ["1"] * len(tokens))


def _order(config: RankingConfig) -> list[str]:
    """Return the school names of the stored order."""
    return [e.team.school for e in config.manual_entries.select_related("team")]


def test_polls_combine_by_average_rank(world: World) -> None:
    """AP and Coaches give Alpha and Bravo the top two; unlisted teams go below."""
    config = save_consensus(
        world.owner, _config(world), _rows("poll:ap", "poll:coaches")
    )
    assert config.is_consensus
    assert config.is_manual
    assert config.owner == world.owner
    # Alpha 1.5, Bravo 1.5 (tie broken by name), Charlie 3.5, Echo 4.0, Delta 4.5.
    assert _order(config) == ["Alpha", "Bravo", "Charlie", "Echo", "Delta"]
    first = config.manual_entries.select_related("team").first()
    assert first is not None
    assert first.note == "Average rank 1.5, listed by 2 of 2 sources"
    assert config.consensus_sources.count() == 2


def test_member_ranking_and_rating_sources(world: World) -> None:
    """A ranking and a computer rating can be sources alongside a poll."""
    rows = _rows("poll:ap", f"ranking:{world.ranking.slug}", "rating:sp")
    config = save_consensus(world.owner, _config(world), rows)
    assert len(_order(config)) == 5
    assert {s.kind for s in config.consensus_sources.all()} == {
        "poll",
        "ranking",
        "rating",
    }


def test_listed_only_and_borda_options(world: World) -> None:
    """The method and unranked rule come from the config."""
    config = _config(
        world,
        combine_method=CombineMethod.BORDA,
        unranked_rule=UnrankedRule.LISTED_ONLY,
    )
    saved = save_consensus(world.owner, config, _rows("poll:ap", "poll:coaches"))
    first = saved.manual_entries.select_related("team").first()
    assert first is not None
    assert first.note.startswith("24.5 Borda points")
    # Echo is listed only by Coaches (rank 3, 22 points), above Charlie's 22 and 21.
    assert _order(saved)[0] in {"Alpha", "Bravo"}


def test_needs_two_valid_sources(world: World) -> None:
    """Fewer than two sources, a bad weight, a missing release and a bad week fail."""
    with pytest.raises(ValidationError, match="at least 2"):
        save_consensus(world.owner, _config(world), _rows("poll:ap"))
    bad_weight = parse_source_rows(["poll:ap", "poll:coaches"], ["1", "0"])
    with pytest.raises(ValidationError, match="Weight must be"):
        save_consensus(world.owner, _config(world), bad_weight)
    with pytest.raises(ValidationError, match="no release"):
        save_consensus(world.owner, _config(world), _rows("poll:ap", "poll:cfp"))
    with pytest.raises(ValidationError, match="no ratings"):
        save_consensus(world.owner, _config(world), _rows("poll:ap", "rating:fpi"))
    with pytest.raises(ValidationError, match="week that has a stored poll"):
        save_consensus(
            world.owner, _config(world, week=9), _rows("poll:ap", "poll:coaches")
        )
    other_week = save_manual_ranking(
        RankingConfig(title="W4", season=world.season, week=4),
        world.owner,
        [ManualRow(team=world.teams["Alpha"])],
    )
    with pytest.raises(ValidationError, match="different week"):
        save_consensus(
            world.owner,
            _config(world),
            _rows("poll:ap", f"ranking:{other_week.slug}"),
        )
    assert not RankingConfig.objects.filter(title="Consensus").exists()


def test_it_is_a_snapshot_until_recomputed(world: World) -> None:
    """Changing a source does not move the result; recompute does, owner only."""
    config = save_consensus(
        world.owner, _config(world), _rows("poll:ap", "poll:coaches")
    )
    order = _order(config)
    ap = config.consensus_sources.get(poll_type="ap")
    assert ap.label == "AP Top 25"
    entry = PollEntry.objects.get(
        poll__poll_type="ap",
        poll__season=world.season,
        team_season__team=world.teams["Delta"],
    )
    entry.rank = 1
    entry.save()
    assert _order(RankingConfig.objects.get(pk=config.pk)) == order
    with pytest.raises(PermissionDenied):
        recompute(UserFactory.create(), config)
    refreshed = recompute(world.owner, config)
    assert _order(refreshed) != order


def test_hash_changes_with_method_and_sources(world: World) -> None:
    """The config hash covers the method, rule, sources and weights."""
    one = save_consensus(world.owner, _config(world), _rows("poll:ap", "poll:coaches"))
    two = save_consensus(
        world.owner,
        _config(world, title="Other", combine_method=CombineMethod.BORDA),
        _rows("poll:ap", "poll:coaches"),
    )
    three = save_consensus(
        world.owner,
        _config(world, title="Third"),
        parse_source_rows(["poll:ap", "poll:coaches"], ["1", "2"]),
    )
    assert len({one.config_hash, two.config_hash, three.config_hash}) == 3


def test_visibility_follows_the_most_restrictive_source(world: World) -> None:
    """Someone else's link-only ranking forces link-only; your own does not."""
    world.ranking.visibility = Visibility.LINK_ONLY
    world.ranking.save()
    rows = _rows("poll:ap", f"ranking:{world.ranking.slug}")
    me = UserFactory.create()
    assert effective_visibility(me, rows, Visibility.INSTANCE_PUBLIC) == "link_only"
    assert (
        effective_visibility(world.owner, rows, Visibility.INSTANCE_PUBLIC)
        == "instance_public"
    )
    config = save_consensus(
        me, _config(world, visibility=Visibility.INSTANCE_PUBLIC), rows
    )
    assert config.visibility == Visibility.LINK_ONLY
    world.ranking.visibility = Visibility.INSTANCE_PUBLIC
    world.ranking.save()
    public = save_consensus(
        me,
        _config(world, title="Pub", visibility=Visibility.INSTANCE_PUBLIC),
        _rows("poll:ap", f"ranking:{world.ranking.slug}"),
    )
    assert public.visibility == Visibility.INSTANCE_PUBLIC


def test_hidden_ranking_cannot_be_combined_by_others(world: World) -> None:
    """A member may combine only rankings they may open."""
    world.ranking.hidden_by_staff = True
    world.ranking.save()
    rows = _rows("poll:ap", f"ranking:{world.ranking.slug}")
    with pytest.raises(ValidationError, match="cannot combine"):
        save_consensus(UserFactory.create(), _config(world), rows)
    assert save_consensus(world.owner, _config(world), rows).pk
    choices = {c.token for c in source_choices(UserFactory.create(), _config(world))}
    assert f"ranking:{world.ranking.slug}" not in choices
    assert "poll:ap" in choices


def test_results_fork_and_predictive(world: World) -> None:
    """Results explain the basis, a fork copies the recipe, and it cannot be predictive."""
    config = save_consensus(
        world.owner, _config(world), _rows("poll:ap", "poll:coaches")
    )
    results = build_results(config)
    assert results.basis.startswith("Consensus of AP Top 25, Coaches Poll for Week 5")
    assert [r.team for r in results.rows][:2] == ["Alpha", "Bravo"]
    fork = fork_ranking(UserFactory.create(), config)
    assert fork.is_consensus
    assert fork.consensus_sources.count() == 2
    assert fork.config_hash == config.config_hash
    with pytest.raises(ValidationError):
        make_predictive(world.owner, config)


def test_http_flow_and_permissions(client: Client, world: World) -> None:
    """Create, add a source, recompute and edit over HTTP; only the owner edits."""
    owner = _login(client, world.owner)
    assert owner.get("/rankings/new/consensus/").status_code == 200
    options = {
        "title": "Web",
        "week_season_type": "regular",
        "week": "5",
        "combine_method": "average_rank",
        "unranked_rule": "placeholder",
        "visibility": "link_only",
        "season": str(world.season.year),
    }
    added = owner.post(
        "/rankings/new/consensus/",
        options | {"action": "add_source", "pick_source": "poll:ap"},
    )
    assert added.status_code == 200
    assert "AP Top 25" in added.content.decode()
    saved = owner.post(
        "/rankings/new/consensus/",
        options | {"source": ["poll:ap", "poll:coaches"], "weight": ["1", "1"]},
    )
    assert saved.status_code == 302
    config = RankingConfig.objects.get(title="Web")
    edit = f"/rankings/{config.slug}/combine/"
    assert saved.headers["Location"] == f"/r/{config.slug}/"
    page = owner.get(f"/r/{config.slug}/").content.decode()
    assert "Consensus" in page
    assert edit in page
    assert owner.get(edit).status_code == 200
    removed = owner.post(
        edit,
        options | {"source": ["poll:ap", "poll:coaches"], "remove_source": "poll:ap"},
    )
    assert "Add a source" in removed.content.decode()
    assert owner.post(edit, {"action": "recompute"}).status_code == 302
    bad = owner.post(edit, options | {"source": ["poll:ap"], "weight": ["1"]})
    assert bad.status_code == 200
    assert "at least 2" in bad.content.decode()
    # Other routes send it to its own editor or refuse it.
    assert owner.get(f"/rankings/{config.slug}/edit/").headers["Location"] == edit
    assert owner.get(f"/rankings/{config.slug}/order/").status_code == 404
    assert owner.get(f"/rankings/{world.ranking.slug}/combine/").status_code == 404

    for visitor, expected in (
        (Client(), 302),
        (_login(Client(), UserFactory.create()), 403),
        (_login(Client(), UserFactory.create(staff=True)), 403),
    ):
        assert visitor.get(edit).status_code == expected
        assert visitor.post(edit, {"action": "recompute"}).status_code == expected
    assert Client().get("/rankings/new/consensus/").status_code == 302
