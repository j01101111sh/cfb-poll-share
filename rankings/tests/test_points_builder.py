"""Tests for the game-points builder: parsing, editor, preview, permissions, export."""

import re
from collections.abc import Iterable
from decimal import Decimal
from typing import cast

import pytest
from django.http import HttpResponseRedirect, QueryDict, StreamingHttpResponse
from django.test import Client

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import PredictiveModel
from predictions.services.classify import make_predictive, snapshot_config
from predictions.services.team_scores import score_teams_as_of
from rankings.models import Comparison, Mode, PointsRule, RankingConfig, RuleKind
from rankings.services.points_scheme import (
    MAX_RULES,
    new_row,
    parse_rule_rows,
    row_errors,
)
from rankings.tests.factories import PointsRuleFactory, RankingConfigFactory
from rankings.tests.support_points import YARDS, World, kickoff, play
from stats.models import StatDefinition

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

NEW = "/rankings/new/points/"


def _owner(config: RankingConfig) -> User:
    """Return the ranking's owner, which tests always set."""
    assert config.owner is not None
    return cast(User, config.owner)


def _login(user: User) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _post(points_world: World, **extra: object) -> dict[str, object]:
    """Return a valid save post: options plus a win rule and a yards rule."""
    data: dict[str, object] = {
        "title": "Points",
        "season": str(points_world.season.pk),
        "cohort": "fbs",
        "conference": "",
        "aggregation": "per_game",
        "visibility": "link_only",
        "rule_kind": ["win", "stat_threshold", "margin_band"],
        "rule_stat": ["", YARDS, ""],
        "rule_comparison": ["", "gte", ""],
        "rule_threshold": ["", "400", ""],
        "rule_min": ["", "", "21"],
        "rule_max": ["", "", ""],
        "rule_points": ["3", "1.5", "2"],
        "action": "save",
    }
    data.update(extra)
    return data


def test_parse_rows_reads_each_kind(points_world: World) -> None:
    """Posted lists become rows with parsed values and no errors."""
    rows = parse_rule_rows(_query(_post(points_world)))
    assert [r.kind for r in rows] == ["win", "stat_threshold", "margin_band"]
    assert rows[1].threshold == 400
    assert rows[1].stat is not None
    assert rows[2].margin_min == 21
    assert rows[2].margin_max is None
    assert [r.points for r in rows] == [Decimal("3.00"), Decimal("1.50"), Decimal(2)]
    assert row_errors(rows) == []


def _query(data: dict[str, object]) -> QueryDict:
    """Return ``data`` as a query dict, as a form post would arrive."""
    query = QueryDict(mutable=True)
    for key, value in data.items():
        query.setlist(key, value if isinstance(value, list) else [str(value)])
    return query


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"rule_points": ["0", "1", "2"]}, "Rule 1"),
        ({"rule_points": ["x", "1", "2"]}, "Rule 1"),
        ({"rule_points": ["5000", "1", "2"]}, "Rule 1"),
        ({"rule_stat": ["", "", ""]}, "Choose a stat"),
        ({"rule_stat": ["", "team.nope", ""]}, "Choose a stat"),
        ({"rule_threshold": ["", "", ""]}, "Level"),
        ({"rule_threshold": ["", "inf", ""]}, "Level"),
        ({"rule_min": ["", "", ""]}, "lower limit"),
        ({"rule_min": ["", "", "30"], "rule_max": ["", "", "20"]}, "above"),
    ],
)
def test_bad_rules_are_reported(
    points_world: World, change: dict[str, object], message: str
) -> None:
    """Each kind of mistake gives a message and blocks saving."""
    rows = parse_rule_rows(_query(_post(points_world, **change)))
    assert any(message in problem for problem in row_errors(rows))


def test_empty_and_oversized_schemes() -> None:
    """A scheme needs a rule and has an upper limit."""
    assert row_errors([]) == ["Add at least one rule."]
    rows = [new_row("win")] * (MAX_RULES + 1)
    for row in rows:
        assert row is not None
        row.points = Decimal(1)
    assert "at most" in row_errors([r for r in rows if r])[0]
    assert new_row("nonsense") is None


def test_short_lists_cannot_misalign_rows(points_world: World) -> None:
    """A hand-made post with short lists reads the missing cells as blank."""
    data = _post(points_world, rule_points=["3"], rule_stat=[], rule_comparison=[])
    rows = parse_rule_rows(_query(data))
    assert rows[0].points == Decimal(3)
    assert "Choose a stat" in rows[1].error


def test_create_edit_and_view(points_world: World) -> None:
    """A member saves a scheme, sees it on its page, and edits it."""
    owner = UserFactory.create()
    client = _login(owner)
    assert client.get(NEW).status_code == 200
    response = client.post(NEW, _post(points_world))
    assert response.status_code == 302
    config = RankingConfig.objects.get(title="Points")
    assert config.mode == Mode.POINTS
    assert config.owner == owner
    assert config.points_rules.count() == 3
    page = client.get(f"/r/{config.slug}/?tab=recipe")
    assert page.status_code == 200
    assert b"Win the game" in page.content
    assert b"Total yards at least 400" in page.content
    editor = client.get(f"/rankings/{config.slug}/points/")
    assert editor.status_code == 200
    assert b"Total yards" in editor.content
    old_hash = config.config_hash
    edit = _post(
        points_world,
        rule_kind=["win"],
        rule_stat=[""],
        rule_comparison=[""],
        rule_threshold=[""],
        rule_min=[""],
        rule_max=[""],
        rule_points=["5"],
    )
    assert client.post(f"/rankings/{config.slug}/points/", edit).status_code == 302
    config.refresh_from_db()
    assert config.points_rules.get().points == Decimal(5)
    assert config.config_hash != old_hash
    # The ordinary builder sends a game-points ranking to its own editor.
    redirect = client.get(f"/rankings/{config.slug}/edit/")
    assert redirect.status_code == 302
    assert isinstance(redirect, HttpResponseRedirect)
    assert redirect.url == f"/rankings/{config.slug}/points/"


def test_save_errors_redraw(points_world: World) -> None:
    """A bad scheme is not saved, and the page shows the problem."""
    client = _login(UserFactory.create())
    response = client.post(NEW, _post(points_world, rule_points=["0", "1", "2"]))
    assert response.status_code == 200
    assert b"Rule 1" in response.content
    assert not RankingConfig.objects.filter(title="Points").exists()


def test_add_and_remove_rule_without_javascript(points_world: World) -> None:
    """Add and remove buttons redraw the form and keep what was typed."""
    client = _login(UserFactory.create())
    added = client.post(NEW, {**_post(points_world), "add_rule": "loss", "action": ""})
    assert added.status_code == 200
    assert added.content.count(b'name="rule_kind"') == 4
    removed = client.post(
        NEW, {**_post(points_world), "remove_rule": "0", "action": ""}
    )
    assert removed.content.count(b'name="rule_kind"') == 2
    assert not RankingConfig.objects.exists()


def test_preview_shows_top_teams(points_world: World) -> None:
    """The live preview ranks teams from the season so far, saving nothing."""
    play(points_world, "Alpha", "Bravo", (30, 10), yards=(450, 300))
    client = _login(UserFactory.create())
    response = client.post("/rankings/preview/points/", _post(points_world))
    assert response.status_code == 200
    assert b"Alpha" in response.content
    assert b"2031 season" in response.content
    bad = client.post("/rankings/preview/points/", _post(points_world, rule_kind=[]))
    assert b"Add at least one rule" in bad.content
    assert not RankingConfig.objects.exists()
    assert (
        Client().post("/rankings/preview/points/", _post(points_world)).status_code
        == 302
    )


def test_only_the_owner_may_edit(points_world: World) -> None:
    """Other members, staff and anonymous visitors cannot open or post the editor."""
    config = RankingConfigFactory.create(mode=Mode.POINTS, season=points_world.season)
    PointsRuleFactory.create(config=config)
    url = f"/rankings/{config.slug}/points/"
    assert Client().get(url).status_code == 302
    assert _login(UserFactory.create()).get(url).status_code == 403
    staff = _login(UserFactory.create(staff=True))
    assert staff.get(url).status_code == 403
    assert staff.post(url, _post(points_world)).status_code == 403
    assert _login(_owner(config)).get(url).status_code == 200


def test_other_modes_have_no_points_editor(points_world: World) -> None:
    """A formula ranking is not editable through the game-points editor."""
    config = RankingConfigFactory.create(season=points_world.season)
    assert (
        _login(_owner(config)).get(f"/rankings/{config.slug}/points/").status_code
        == 404
    )


def test_viewing_and_fork(points_world: World) -> None:
    """Members open it by link, anonymous cannot, and a fork is editable by its new owner."""
    config = RankingConfigFactory.create(mode=Mode.POINTS, season=points_world.season)
    PointsRuleFactory.create(config=config)
    config.save()
    other = UserFactory.create()
    assert Client().get(f"/r/{config.slug}/").status_code == 302
    client = _login(other)
    assert client.get(f"/r/{config.slug}/").status_code == 200
    forked = client.post(f"/rankings/{config.slug}/fork/")
    assert forked.status_code == 302
    fork = RankingConfig.objects.get(forked_from=config)
    assert fork.owner == other
    assert fork.points_rules.count() == 1
    assert client.get(f"/rankings/{fork.slug}/points/").status_code == 200


def test_export_and_gallery(points_world: World) -> None:
    """A game-points ranking exports like any other and appears in the gallery."""
    play(points_world, "Alpha", "Bravo", (30, 10))
    owner = UserFactory.create()
    client = _login(owner)
    client.post(NEW, _post(points_world, visibility="instance_public"))
    config = RankingConfig.objects.get(title="Points")
    csv = client.get(f"/r/{config.slug}/export/?format=csv")
    assert isinstance(csv, StreamingHttpResponse)
    assert csv.status_code == 200
    assert b"Alpha" in b"".join(cast("Iterable[bytes]", csv.streaming_content))
    assert b"Game points" in client.get("/rankings/", {"tab": "all"}).content


def test_predictive_snapshot_is_frozen_and_scored_as_of(points_world: World) -> None:
    """A model copies the rules, ignores later edits, and only sees games before the cutoff."""
    play(points_world, "Alpha", "Bravo", (30, 10), week=1)
    play(points_world, "Alpha", "Charlie", (30, 10), week=2)
    play(points_world, "Bravo", "Charlie", (10, 30), week=3)
    owner = UserFactory.create()
    config = RankingConfigFactory.create(
        owner=owner, mode=Mode.POINTS, season=points_world.season, aggregation="total"
    )
    PointsRuleFactory.create(config=config, kind=RuleKind.WIN, points=Decimal(3))
    stat = StatDefinition.objects.get(key=YARDS)
    PointsRuleFactory.create(
        config=config,
        kind=RuleKind.STAT_THRESHOLD,
        stat=stat,
        comparison=Comparison.AT_LEAST,
        threshold=400,
        points=Decimal(1),
    )
    config.save()
    model = make_predictive(owner, config)
    assert isinstance(model, PredictiveModel)
    frozen = dict(model.config_snapshot)
    assert frozen["mode"] == "points"
    assert len(frozen["rules"]) == 2
    assert frozen["normalization"] == "zscore"
    # Changing the ranking afterwards never changes the model.
    PointsRule.objects.filter(config=config).delete()
    config.save()
    assert snapshot_config(config)["rules"] == []
    assert PredictiveModel.objects.get(pk=model.pk).config_snapshot == frozen

    early = score_teams_as_of(model, points_world.season.year, kickoff(2))
    late = score_teams_as_of(model, points_world.season.year, kickoff(4))
    ids = {n: ts.team_id for n, ts in points_world.teams.items()}
    assert set(early.scores) == {ids["Alpha"], ids["Bravo"]}  # week 1 game only
    assert set(late.scores) == {ids["Alpha"], ids["Bravo"], ids["Charlie"]}
    assert early.scores[ids["Alpha"]].composite > early.scores[ids["Bravo"]].composite
    # No lookahead: a result at the cutoff moves nothing before it.
    play(points_world, "Charlie", "Alpha", (60, 0), week=2)
    again = score_teams_as_of(model, points_world.season.year, kickoff(2))
    assert again.scores == early.scores


HTMX_HEADERS = {"HX-Request-Type": "partial"}


def test_htmx_add_rule_returns_fragment_with_focus_and_status(
    points_world: World,
) -> None:
    """An htmx add sends the rules section, preview and status, not the page."""
    client = _login(UserFactory.create())
    response = client.post(
        NEW, {**_post(points_world), "add_rule": "loss"}, headers=HTMX_HEADERS
    )
    body = response.content.decode()
    assert response.status_code == 200
    assert "HX-Request-Type" in response["Vary"]
    assert "<html" not in body
    assert 'id="rules-section"' in body
    assert body.count('name="rule_kind"') == 4
    assert 'id="points-preview" hx-swap-oob="innerHTML"' in body
    assert "Added " in body.split('id="builder-status"')[1]
    # The new rule's points field takes focus.
    assert body.count("data-autofocus") == 1
    assert not RankingConfig.objects.exists()


def test_htmx_remove_rule_focuses_heading_and_announces(points_world: World) -> None:
    """An htmx remove drops the rule, announces it and focuses the heading."""
    client = _login(UserFactory.create())
    response = client.post(
        NEW, {**_post(points_world), "remove_rule": "0"}, headers=HTMX_HEADERS
    )
    body = response.content.decode()
    assert body.count('name="rule_kind"') == 2
    assert "Removed " in body.split('id="builder-status"')[1]
    assert "data-autofocus" in body.split('id="rules-title"')[1].split(">")[0]


def test_plain_add_rule_still_draws_whole_page(points_world: World) -> None:
    """Without htmx the add button posts the full page, as before."""
    client = _login(UserFactory.create())
    body = client.post(
        NEW, {**_post(points_world), "add_rule": "loss"}
    ).content.decode()
    assert "<html" in body
    assert "hx-swap-oob" not in body


def test_points_buttons_are_submit_buttons_with_htmx_upgrade(
    points_world: World,
) -> None:
    """Add and remove stay real submit buttons that htmx upgrades."""
    client = _login(UserFactory.create())
    body = client.post(
        NEW, {**_post(points_world), "add_rule": "bogus"}
    ).content.decode()
    assert re.search(r'type="submit"\s+name="add_rule"', body)
    assert re.search(r'type="submit"\s+name="remove_rule"', body)
    assert f'hx-post="{NEW}"' in body
    assert 'hx-sync="#points-form:replace"' in body
    form = body.split('id="points-form"')[1]
    assert form.index('value="save"') < form.index('name="add_rule"')
