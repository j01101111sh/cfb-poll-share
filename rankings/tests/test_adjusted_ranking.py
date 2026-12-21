"""Tests for human-assisted rankings: start, adjust, results and permissions."""

from dataclasses import dataclass

import pytest
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.services.classify import make_predictive
from rankings.models import RankingConfig, Visibility
from rankings.services.adjusted import (
    AdjustRow,
    adjust_errors,
    create_adjusted,
    move_adjusted,
    parse_adjust_rows,
    save_adjusted,
)
from rankings.services.forking import fork_ranking
from rankings.services.manual import ManualRow, save_manual_ranking
from rankings.services.ranking_results import build_results
from rankings.services.results_table import build_results_table
from rankings.tests.factories import RankingConfigFactory
from rankings.tests.support_results import build_ranking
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
    """A season, four teams and a hand-ordered base ranking owned by ``owner``."""

    season: Season
    teams: dict[str, Team]
    owner: User
    base: RankingConfig


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    """Rankings with the same recipe share cached results, so start clean."""
    cache.clear()


@pytest.fixture
def world() -> World:
    """Create a base ranking Alpha, Bravo, Charlie, Delta with a week 5 AP poll."""
    season = SeasonFactory.create(year=2031)
    teams: dict[str, Team] = {}
    poll = PollFactory.create(season=season, week=5)
    for rank, name in enumerate(NAMES, start=1):
        teams[name] = TeamFactory.create(school=name)
        team_season = TeamSeasonFactory.create(season=season, team=teams[name])
        PollEntryFactory.create(poll=poll, team_season=team_season, rank=rank)
    owner = UserFactory.create()
    base = save_manual_ranking(
        RankingConfig(
            title="Base",
            season=season,
            week_season_type="regular",
            week=5,
            visibility=Visibility.INSTANCE_PUBLIC,
        ),
        owner,
        [ManualRow(team=teams[n], note=f"{n} note") for n in NAMES],
    )
    return World(season=season, teams=teams, owner=owner, base=base)


def _login(client: Client, user: User) -> Client:
    """Sign ``client`` in as ``user`` and return it."""
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _post(
    config: RankingConfig, order: tuple[str, ...], **extra: object
) -> dict[str, object]:
    """Return the form data that posts ``order`` for ``config``."""
    ids = {
        e.team.school: e.team_id for e in config.manual_entries.select_related("team")
    }
    data: dict[str, object] = {
        "team": [str(ids[n]) for n in order],
        "note": ["" for _ in order],
    }
    return data | extra


def test_create_copies_computed_order_and_leaves_base_alone(world: World) -> None:
    """The copy records computed ranks, links the base and does not touch it."""
    before = world.base.config_hash
    other = UserFactory.create()
    copy = create_adjusted(other, world.base)
    world.base.refresh_from_db()
    assert world.base.config_hash == before
    assert copy.owner == other
    assert copy.adjusted_from == world.base
    assert copy.is_adjusted
    assert copy.visibility == Visibility.LINK_ONLY
    entries = list(copy.manual_entries.select_related("team"))
    assert [(e.team.school, e.position, e.computed_rank) for e in entries] == [
        (n, i, i) for i, n in enumerate(NAMES, start=1)
    ]


def test_create_from_formula_ranking() -> None:
    """A formula ranking is computed and its top teams become the starting order."""
    fixture = build_ranking()
    poll = PollFactory.create(season=fixture.config.season, week=3)
    for rank, ts in enumerate(fixture.teams.values(), start=1):
        PollEntryFactory.create(poll=poll, team_season=ts, rank=rank)
    owner = UserFactory.create()
    copy = create_adjusted(owner, fixture.config)
    names = [e.team.school for e in copy.manual_entries.select_related("team")]
    assert names == ["Alpha", "Bravo", "Charlie"]
    assert copy.week == 3


def test_create_needs_view_permission_and_data(world: World) -> None:
    """A hidden ranking cannot be copied, and a ranking with no teams cannot either."""
    world.base.hidden_by_staff = True
    world.base.save()
    with pytest.raises(PermissionDenied):
        create_adjusted(UserFactory.create(), world.base)
    empty = RankingConfigFactory.create(season=world.season)
    with pytest.raises(ValidationError):
        create_adjusted(world.owner, empty)


def test_move_jumps_over_pinned_teams(world: World) -> None:
    """A pinned team keeps its slot and cannot itself be moved."""
    copy = create_adjusted(world.owner, world.base)
    rows = parse_adjust_rows(
        copy,
        [str(world.teams[n].pk) for n in NAMES],
        [""] * 4,
        [str(world.teams["Bravo"].pk)],
    )
    moved = move_adjusted(rows, str(world.teams["Alpha"].pk), "down")
    assert [r.team.school for r in moved] == ["Charlie", "Bravo", "Alpha", "Delta"]
    assert moved is not rows
    unchanged = move_adjusted(rows, str(world.teams["Bravo"].pk), "up")
    assert unchanged == rows
    assert move_adjusted(rows, str(world.teams["Alpha"].pk), "up") == rows


def test_computed_rank_comes_from_storage_not_the_browser(world: World) -> None:
    """Posted data cannot change a computed rank; unknown teams are dropped."""
    copy = create_adjusted(world.owner, world.base)
    outsider = TeamFactory.create(school="Zulu")
    rows = parse_adjust_rows(
        copy, [str(outsider.pk), str(world.teams["Delta"].pk), "x"], ["", "n"], []
    )
    assert [(r.team.school, r.computed_rank, r.note) for r in rows] == [
        ("Delta", 4, "n")
    ]


def test_errors_for_added_teams_pins_notes_and_limit(world: World) -> None:
    """The server enforces fixed teams, pinned slots, note size and move limit."""
    copy = create_adjusted(world.owner, world.base)
    rows = parse_adjust_rows(
        copy,
        [str(world.teams[n].pk) for n in ("Delta", "Bravo", "Charlie", "Alpha")],
        [""] * 4,
        [],
    )
    assert adjust_errors(copy, rows, None) == []
    assert any("more than 2" in e for e in adjust_errors(copy, rows, 2))
    rows = parse_adjust_rows(
        copy,
        [str(world.teams[n].pk) for n in ("Alpha", "Bravo", "Charlie")],
        [""] * 3,
        [],
    )
    assert adjust_errors(copy, rows, None) == [
        "Teams can be moved but not added or removed."
    ]
    rows[1].note = "x" * 281
    assert any("at most 280" in e for e in adjust_errors(copy, rows, None))
    copy.manual_entries.filter(team=world.teams["Alpha"]).update(pinned=True)
    rows = parse_adjust_rows(
        copy,
        [str(world.teams[n].pk) for n in ("Delta", "Bravo", "Charlie", "Alpha")],
        [""] * 4,
        [str(world.teams["Alpha"].pk)],
    )
    assert any("Pinned to place 1" in e for e in adjust_errors(copy, rows, None))


def test_save_keeps_computed_ranks_and_moves_hash(world: World) -> None:
    """Saving stores the new order, the pins and the limit but not computed ranks."""
    copy = create_adjusted(world.owner, world.base)
    before = copy.config_hash
    order = ("Bravo", "Alpha", "Charlie", "Delta")
    rows = [
        AdjustRow(team=world.teams[n], computed_rank=99, pinned=n == "Delta")
        for n in order
    ]
    save_adjusted(copy, world.owner, rows, 3)
    copy.refresh_from_db()
    assert copy.max_move == 3
    assert copy.config_hash != before
    got = [
        (e.team.school, e.position, e.computed_rank, e.pinned)
        for e in copy.manual_entries.select_related("team")
    ]
    assert got == [
        ("Bravo", 1, 2, False),
        ("Alpha", 2, 1, False),
        ("Charlie", 3, 3, False),
        ("Delta", 4, 4, True),
    ]
    with pytest.raises(PermissionDenied):
        save_adjusted(copy, UserFactory.create(), rows, None)


def test_results_show_computed_rank_moved_and_poll_deltas(world: World) -> None:
    """The table shows computed rank and places moved beside the poll columns."""
    copy = create_adjusted(world.owner, world.base)
    rows = [
        AdjustRow(team=world.teams[n], computed_rank=None)
        for n in ("Bravo", "Alpha", "Charlie", "Delta")
    ]
    save_adjusted(copy, world.owner, rows, None)
    results = build_results(copy)
    assert results.adjusted
    by_team = {r.team: r for r in results.rows}
    assert by_team["Bravo"].moved == 1
    assert by_team["Alpha"].moved == -1
    assert by_team["Delta"].moved == 0
    assert by_team["Bravo"].deltas["ap"].text == "▲1"
    table = build_results_table(results)
    labels = [c.label for c in table.columns]
    assert "Computed" in labels
    assert "Moved" in labels
    plain = build_results(world.base)
    assert "Computed" not in [c.label for c in build_results_table(plain).columns]


def test_http_flow_and_permissions(client: Client, world: World) -> None:
    """Start, adjust and save over HTTP; only the owner may open the editor."""
    other = _login(client, UserFactory.create())
    start = f"/rankings/{world.base.slug}/adjust/start/"
    response = other.post(start, {"week": "regular-5"})
    assert response.status_code == 302
    copy = RankingConfig.objects.get(adjusted_from=world.base)
    url = f"/rankings/{copy.slug}/adjust/"
    assert response.headers["Location"] == url
    assert other.get(url).status_code == 200
    moved = other.post(
        url, _post(copy, NAMES) | {"move_down": str(world.teams["Alpha"].pk)}
    )
    assert moved.status_code == 200
    saved = other.post(
        url, _post(copy, ("Bravo", "Alpha", "Charlie", "Delta"), max_move="2")
    )
    assert saved.status_code == 302
    detail = other.get(f"/r/{copy.slug}/?tab=recipe")
    assert detail.status_code == 200
    assert "Human-adjusted" in detail.content.decode()
    assert other.get(f"/rankings/{copy.slug}/order/").status_code == 404
    assert other.get(f"/rankings/{copy.slug}/edit/").status_code == 302

    for visitor in (
        Client(),
        _login(Client(), UserFactory.create()),
        _login(Client(), UserFactory.create(staff=True)),
    ):
        assert visitor.get(url).status_code in {302, 403}
        assert visitor.post(url, _post(copy, NAMES)).status_code in {302, 403}
    anonymous = Client()
    assert anonymous.post(start).status_code == 302
    staff = _login(Client(), UserFactory.create(staff=True))
    assert staff.get(url).status_code == 403
    assert _login(Client(), UserFactory.create()).get(url).status_code == 403


def test_pin_toggle_and_bad_limit_over_http(client: Client, world: World) -> None:
    """Toggling a pin redraws the page; a bad limit shows an error and saves nothing."""
    owner = _login(client, world.owner)
    copy = create_adjusted(world.owner, world.base)
    url = f"/rankings/{copy.slug}/adjust/"
    pinned = owner.post(
        url, _post(copy, NAMES) | {"toggle_pin": str(world.teams["Alpha"].pk)}
    )
    assert "Unpin" in pinned.content.decode()
    bad = owner.post(url, _post(copy, NAMES, max_move="0"))
    assert bad.status_code == 200
    assert "must be 1 or more" in bad.content.decode()
    over = owner.post(
        url, _post(copy, ("Delta", "Bravo", "Charlie", "Alpha"), max_move="1")
    )
    assert over.status_code == 200
    assert "more than 1 places" in over.content.decode()


def test_start_on_unreachable_ranking_fails_cleanly(
    client: Client, world: World
) -> None:
    """A ranking that cannot be adjusted explains why instead of crashing."""
    empty = RankingConfigFactory.create(season=world.season, owner=world.owner)
    _login(client, world.owner)
    response = client.post(f"/rankings/{empty.slug}/adjust/start/")
    assert response.status_code == 422
    assert "no ranked teams" in response.content.decode()


def test_cannot_be_made_predictive(world: World) -> None:
    """Adjusted rankings cannot be classified as predictive (like hand-ordered ones)."""
    copy = create_adjusted(world.owner, world.base)
    with pytest.raises(ValidationError):
        make_predictive(world.owner, copy)


def test_fork_keeps_computed_ranks_and_pins(world: World) -> None:
    """A fork of an adjusted ranking keeps its history and pins."""
    copy = create_adjusted(world.owner, world.base)
    copy.manual_entries.filter(team=world.teams["Alpha"]).update(pinned=True)
    copy.max_move = 2
    copy.visibility = Visibility.INSTANCE_PUBLIC
    copy.save()
    fork = fork_ranking(UserFactory.create(), copy)
    assert fork.is_adjusted
    assert fork.adjusted_from == world.base
    assert fork.max_move == 2
    first = fork.manual_entries.get(team=world.teams["Alpha"])
    assert (first.computed_rank, first.pinned) == (1, True)
