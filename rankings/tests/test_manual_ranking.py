"""Tests for hand-ordered rankings: services, the editor, results and permissions."""

from dataclasses import dataclass

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.services.classify import make_predictive
from rankings.models import ManualRankingEntry, Mode, RankingConfig, Visibility
from rankings.services.forking import fork_ranking
from rankings.services.manual import (
    MAX_TEAMS,
    ManualRow,
    add_team,
    move_team,
    parse_manual_rows,
    remove_team,
    row_errors,
    save_manual_ranking,
)
from rankings.services.ranking_results import build_results
from rankings.services.results_table import build_results_table
from rankings.tests.factories import ManualRankingEntryFactory, RankingConfigFactory
from stats.models import Classification, Season, Team, TeamSeason
from stats.tests.factories import (
    PollEntryFactory,
    PollFactory,
    SeasonFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

SEASON = 2031
NEW = "/rankings/new/manual/"


@dataclass(frozen=True, slots=True)
class World:
    """A season with three FBS teams and one FCS team."""

    season: Season
    teams: dict[str, Team]


@pytest.fixture
def world() -> World:
    """Create the season and its teams."""
    season = SeasonFactory.create(year=SEASON)
    teams: dict[str, Team] = {}
    for name in ("Alpha", "Bravo", "Charlie"):
        teams[name] = TeamFactory.create(school=name)
        TeamSeasonFactory.create(season=season, team=teams[name])
    teams["Delta"] = TeamFactory.create(school="Delta")
    TeamSeasonFactory.create(
        season=season, team=teams["Delta"], classification=Classification.FCS
    )
    return World(season=season, teams=teams)


def _login(client: Client, user: User) -> Client:
    """Sign ``client`` in as ``user`` and return it."""
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _manual(
    owner: User, world: World, order: tuple[str, ...] = ("Alpha", "Bravo", "Charlie")
) -> RankingConfig:
    """Save a hand-ordered week 5 ranking with ``order``."""
    config = RankingConfig(
        title="By hand", season=world.season, week_season_type="regular", week=5
    )
    rows = [ManualRow(team=world.teams[name], note=f"{name} note") for name in order]
    return save_manual_ranking(config, owner, rows)


def _options(world: World, **extra: str) -> dict[str, str]:
    """Return valid posted options for the manual page."""
    return {
        "title": "My order",
        "season": str(world.season.pk),
        "cohort": "fbs",
        "conference": "",
        "week_season_type": "regular",
        "week": "5",
        "visibility": "link_only",
        **extra,
    }


def _post(world: World, names: tuple[str, ...], **extra: str) -> dict[str, object]:
    """Return a save post with the teams in ``names`` order."""
    return {
        **_options(world, **extra),
        "team": [str(world.teams[n].pk) for n in names],
        "note": ["" for _ in names],
        "action": "save",
    }


def test_parse_drops_bad_ids_and_keeps_first_duplicate(world: World) -> None:
    """Unreadable or unknown ids vanish, and a repeated team keeps its first place."""
    alpha, bravo = world.teams["Alpha"].pk, world.teams["Bravo"].pk
    rows = parse_manual_rows(
        [str(alpha), "x", "999999", str(bravo), str(alpha)], [" one ", "", "", "two"]
    )
    assert [r.team.school for r in rows] == ["Alpha", "Bravo"]
    assert [r.note for r in rows] == ["one", "two"]


def test_move_add_remove(world: World) -> None:
    """Moves swap neighbours, edges are no-ops, and adds skip duplicates."""
    rows = parse_manual_rows([str(world.teams[n].pk) for n in ("Alpha", "Bravo")], [])
    bravo = str(world.teams["Bravo"].pk)
    assert [r.team.school for r in move_team(rows, bravo, "up")] == ["Bravo", "Alpha"]
    assert [r.team.school for r in move_team(rows, bravo, "down")] == ["Alpha", "Bravo"]
    assert len(add_team(rows, bravo)) == 2
    assert len(add_team(rows, str(world.teams["Charlie"].pk))) == 3
    assert [r.team.school for r in remove_team(rows, bravo)] == ["Alpha"]


def test_row_errors_cover_size_cohort_and_notes(world: World) -> None:
    """Empty, too many, wrong-cohort and over-long notes are all reported."""
    config = RankingConfig(season=world.season)
    assert row_errors(config, []) == ["Add at least one team."]
    fcs = ManualRow(team=world.teams["Delta"])
    assert "Delta" in row_errors(config, [fcs])[0]
    long_note = ManualRow(team=world.teams["Alpha"], note="x" * 281)
    assert "280" in row_errors(config, [long_note])[0]
    many = [ManualRow(team=world.teams["Alpha"])] * (MAX_TEAMS + 1)
    assert any("at most" in message for message in row_errors(config, many))


def test_create_saves_order_owner_and_mode(client: Client, world: World) -> None:
    """Posting the page makes a manual ranking owned by the member, in order."""
    user = UserFactory.create()
    response = _login(client, user).post(
        NEW, _post(world, ("Charlie", "Alpha"), title="Mine")
    )
    config = RankingConfig.objects.get(title="Mine")
    assert response.status_code == 302
    assert response["Location"] == f"/r/{config.slug}/"
    assert config.owner == user
    assert config.mode == Mode.MANUAL
    assert config.week_key == "regular-5"
    entries = list(config.manual_entries.values_list("team__school", "position"))
    assert entries == [("Charlie", 1), ("Alpha", 2)]


def test_reorder_updates_positions_and_hash(client: Client, world: World) -> None:
    """Posting a new order rewrites positions and changes the config hash."""
    owner = UserFactory.create()
    config = _manual(owner, world)
    before = config.config_hash
    _login(client, owner).post(
        f"/rankings/{config.slug}/order/",
        _post(world, ("Charlie", "Bravo", "Alpha"), title="By hand"),
    )
    config.refresh_from_db()
    order = list(config.manual_entries.values_list("team__school", flat=True))
    assert order == ["Charlie", "Bravo", "Alpha"]
    assert config.config_hash != before
    assert config.owner == owner


def test_notes_do_not_change_the_hash(world: World) -> None:
    """A note cannot change the order, so it leaves the hash alone."""
    config = _manual(UserFactory.create(), world)
    before = config.config_hash
    ManualRankingEntry.objects.filter(config=config).update(note="changed")
    config.save()
    assert config.config_hash == before


def test_formula_hash_ignores_manual_fields(world: World) -> None:
    """Formula rankings keep their old hash payload (no manual keys)."""
    a = RankingConfigFactory.create(week_season_type="postseason")
    b = RankingConfigFactory.create(week_season_type="regular")
    assert a.config_hash == b.config_hash


def test_server_rejects_bad_order(client: Client, world: World) -> None:
    """Wrong-cohort teams and an empty order are refused, and nothing is saved."""
    user = UserFactory.create()
    _login(client, user)
    fcs = client.post(NEW, _post(world, ("Delta",)))
    empty = client.post(NEW, _post(world, ()))
    assert fcs.status_code == empty.status_code == 200
    assert b"Not in this ranking" in fcs.content
    assert b"Add at least one team" in empty.content
    assert not RankingConfig.objects.exists()


def test_buttons_work_without_script(client: Client, world: World) -> None:
    """Add, move and remove post and redraw without saving."""
    owner = UserFactory.create()
    config = _manual(owner, world, ("Alpha", "Bravo"))
    _login(client, owner)
    url = f"/rankings/{config.slug}/order/"
    base = _post(world, ("Alpha", "Bravo"), title="By hand")
    base.pop("action")
    added = client.post(
        url, {**base, "action": "add_team", "pick_team": str(world.teams["Charlie"].pk)}
    )
    assert b'name="team" value="%d"' % world.teams["Charlie"].pk in added.content
    moved = client.post(url, {**base, "move_up": str(world.teams["Bravo"].pk)})
    html = moved.content.decode()
    assert html.index("Bravo</span>") < html.index("Alpha</span>")
    client.post(url, {**base, "remove_team": str(world.teams["Alpha"].pk)})
    assert config.manual_entries.count() == 2


def test_permissions_on_editor(client: Client, world: World) -> None:
    """Only the owner may open or post the editor: staff and others get 403."""
    owner = UserFactory.create()
    config = _manual(owner, world)
    url = f"/rankings/{config.slug}/order/"
    assert client.get(url).status_code == 302  # anonymous: sign in
    assert _login(Client(), UserFactory.create()).get(url).status_code == 403
    staff = _login(Client(), UserFactory.create(staff=True))
    assert staff.get(url).status_code == 403
    assert staff.post(url, _post(world, ("Alpha",))).status_code == 403
    assert _login(Client(), owner).get(url).status_code == 200
    assert config.manual_entries.count() == 3


def test_new_page_requires_sign_in(client: Client) -> None:
    """Anonymous visitors cannot create a hand-ordered ranking."""
    assert client.get(NEW).status_code == 302


def test_modes_do_not_cross(client: Client, world: World) -> None:
    """A manual ranking's builder URL redirects; a formula ranking has no order page."""
    owner = UserFactory.create()
    manual = _manual(owner, world)
    formula = RankingConfigFactory.create(owner=owner)
    _login(client, owner)
    redirect = client.get(f"/rankings/{manual.slug}/edit/")
    assert redirect["Location"] == f"/rankings/{manual.slug}/order/"
    assert client.get(f"/rankings/{formula.slug}/order/").status_code == 404


def test_visibility_follows_ranking_rules(client: Client, world: World) -> None:
    """Other members open a manual ranking by link; anonymous visitors cannot."""
    owner = UserFactory.create()
    config = _manual(owner, world)
    assert client.get(f"/r/{config.slug}/").status_code == 302
    other = _login(Client(), UserFactory.create())
    page = other.get(f"/r/{config.slug}/")
    assert page.status_code == 200
    assert b"Make predictive" not in page.content
    assert b"Fork this ranking" in page.content
    config.hidden_by_staff = True
    config.save(update_fields=["hidden_by_staff"])
    assert other.get(f"/r/{config.slug}/").status_code == 403
    assert _login(Client(), owner).get(f"/r/{config.slug}/").status_code == 200


def test_results_compare_with_polls_for_fewer_than_25(world: World) -> None:
    """A short list shows only its teams, with deltas against the pinned week's polls."""
    config = _manual(UserFactory.create(), world, ("Bravo", "Alpha"))
    poll = PollFactory.create(season=world.season, week=5)
    for rank, name in ((1, "Alpha"), (2, "Bravo")):
        PollEntryFactory.create(
            poll=poll,
            rank=rank,
            team_season=TeamSeason.objects.get(
                season=world.season, team=world.teams[name]
            ),
        )
    results = build_results(config, "regular-1")  # a requested week is ignored
    assert [r.team for r in results.rows] == ["Bravo", "Alpha"]
    assert results.selected_week is not None
    assert results.selected_week.key == "regular-5"
    assert results.rows[0].deltas["ap"].text == "▲1"
    assert results.rows[1].deltas["ap"].text == "▼1"
    assert results.rows[0].deltas["coaches"].text == "—"
    assert "2 teams" in results.basis
    table = build_results_table(results)
    assert "Score" not in [c.label for c in table.columns]
    assert "Note" in [c.label for c in table.columns]


def test_results_without_poll_in_the_week(world: World) -> None:
    """A week with no poll still lists the order, with dashes for every delta."""
    config = _manual(UserFactory.create(), world)
    results = build_results(config)
    assert len(results.rows) == 3
    assert all(d.kind == "no_poll" for r in results.rows for d in r.deltas.values())


def test_detail_page_renders_without_special_template_cases(
    client: Client, world: World
) -> None:
    """The results page shows a manual ranking and its permalink."""
    owner = UserFactory.create()
    config = _manual(owner, world)
    page = _login(client, owner).get(f"/r/{config.slug}/?week=regular-5")
    assert page.status_code == 200
    assert b"Hand-ordered" in page.content
    assert f"/rankings/{config.slug}/order/".encode() in page.content
    assert b"week=5" in page.content


def test_cannot_be_made_predictive(client: Client, world: World) -> None:
    """Classifying a manual ranking is refused with an explanation."""
    owner = UserFactory.create()
    config = _manual(owner, world)
    with pytest.raises(ValidationError, match="hand-ordered"):
        make_predictive(owner, config)
    other = UserFactory.create()
    with pytest.raises(PermissionDenied):
        make_predictive(other, config)
    url = f"/rankings/{config.slug}/make-predictive/"
    assert _login(client, owner).get(url).status_code == 404
    assert client.post(url).status_code == 404


def test_fork_copies_order_and_mode(world: World) -> None:
    """A fork is an owned manual copy with the same order, week and notes."""
    config = _manual(UserFactory.create(), world, ("Charlie", "Alpha"))
    config.visibility = Visibility.INSTANCE_PUBLIC
    config.save()
    fork = fork_ranking(UserFactory.create(), config)
    assert fork.is_manual
    assert fork.week_key == "regular-5"
    assert list(fork.manual_entries.values_list("team__school", "note")) == [
        ("Charlie", "Charlie note"),
        ("Alpha", "Alpha note"),
    ]
    assert fork.config_hash == config.config_hash


def test_gallery_marks_hand_ordered(client: Client, world: World) -> None:
    """The gallery says which rankings are hand-ordered."""
    owner = UserFactory.create()
    config = _manual(owner, world)
    config.visibility = Visibility.INSTANCE_PUBLIC
    config.save()
    page = _login(client, owner).get("/rankings/", {"tab": "all"})
    assert b"Hand-ordered" in page.content


def test_manual_entry_factory_moves_the_hash() -> None:
    """Adding an entry through the signals refreshes the parent's hash."""
    entry = ManualRankingEntryFactory.create()
    first = RankingConfig.objects.get(pk=entry.config_id).config_hash
    ManualRankingEntryFactory.create(config=entry.config, position=2)
    assert RankingConfig.objects.get(pk=entry.config_id).config_hash != first


def test_blank_editor_renders_for_a_member(client: Client, world: World) -> None:
    """Regression: GET of the new page used an unsaved config's related manager."""
    _login(client, UserFactory.create())
    response = client.get(NEW)
    assert response.status_code == 200
    assert b"Add at least one team" not in response.content  # no errors on first view
    assert b'name="team"' not in response.content  # no rows yet
