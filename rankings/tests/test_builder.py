"""Tests for the ranking builder: rows, preview, saving and permissions."""

import re
from decimal import Decimal

import pytest
from django.test import Client
from pytest_django import DjangoAssertNumQueries

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import RankingComponent, RankingConfig
from rankings.services.builder import (
    ComponentRow,
    add_percents,
    build_preview,
    parse_rows,
    picker_groups,
    row_errors,
    save_ranking,
)
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import Season, StatDefinition
from stats.tests.factories import (
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]

SEASON = 2026
# What saving an existing ranking with one stat costs, whatever it held before.
RESAVE_QUERIES = 9
NEW = "/rankings/new/"
PREVIEW = "/rankings/preview/"


@pytest.fixture(autouse=True)
def _season() -> None:
    """Create the season the posted options point at."""
    SeasonFactory.create(year=SEASON)


def _login(client: Client, **traits: bool) -> Client:
    """Sign ``client`` in as a new user and return it."""
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _options(**extra: str) -> dict[str, str]:
    """Return a valid set of posted builder options."""
    return {
        "title": "My ranking",
        "season": str(SEASON),
        "cohort": "fbs",
        "conference": "",
        "normalization": "zscore",
        "missing_policy": "exclude",
        "visibility": "link_only",
    } | extra


def _teams(stat: StatDefinition, values: list[float]) -> list[str]:
    """Create one FBS team per value and return the school names, in order."""
    season = Season.objects.get(year=SEASON)
    schools = []
    for value in values:
        team = TeamFactory.create()
        team_season = TeamSeasonFactory.create(team=team, season=season)
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=stat, value=value
        )
        schools.append(team.school)
    return schools


def test_parse_rows_drops_unknown_duplicate_and_player_stats() -> None:
    """Only active team stats survive, once each."""
    stat = StatDefinitionFactory.create()
    player = StatDefinitionFactory.create(entity="player", key="player.x")
    rows = parse_rows(
        [stat.key, stat.key, "team.nope", player.key], ["2", "3", "1", "1"]
    )
    assert [r.stat.key for r in rows] == [stat.key]
    assert rows[0].weight == Decimal(2)


@pytest.mark.parametrize("raw", ["", "abc", "0", "-1", "101", "nan"])
def test_parse_rows_flags_bad_weights(raw: str) -> None:
    """Unreadable or out-of-range weights keep the row with an error."""
    stat = StatDefinitionFactory.create()
    (row,) = parse_rows([stat.key], [raw])
    assert row.weight is None
    assert row.error
    assert row_errors([row])


def test_parse_rows_rounds_to_four_places() -> None:
    """A weight with extra decimals is rounded to the column's precision."""
    stat = StatDefinitionFactory.create()
    (row,) = parse_rows([stat.key], ["1.234567"])
    assert row.weight == Decimal("1.2346")


def test_row_errors_need_a_stat() -> None:
    """An empty recipe cannot be saved."""
    assert row_errors([]) == ["Add at least one stat."]


def test_add_percents_share_the_total() -> None:
    """Shares add up to 100 and follow the weights."""
    first, second = StatDefinitionFactory.create(), StatDefinitionFactory.create()
    rows = [
        ComponentRow(first, "1", Decimal(1)),
        ComponentRow(second, "3", Decimal(3)),
    ]
    add_percents(rows)
    assert [r.percent for r in rows] == [25.0, 75.0]


def test_picker_groups_by_category_and_skip_added() -> None:
    """Stats are grouped by category and show unit and direction."""
    low = StatDefinitionFactory.create(
        category="defense", higher_is_better=False, label="Points allowed"
    )
    other = StatDefinitionFactory.create(category="passing")
    groups = picker_groups([other.key])
    assert [g.category for g in groups] == ["defense"]
    (item,) = groups[0].stats
    assert item.key == low.key
    assert item.direction == "Lower is better"
    assert item.unit == "Count"


def test_build_preview_ranks_top_teams() -> None:
    """The preview lists teams best first, capped at the limit."""
    stat = StatDefinitionFactory.create()
    schools = _teams(stat, [1, 5, 9])
    config = RankingConfig(season_id=SEASON)
    (row,) = parse_rows([stat.key], ["1"])
    preview = build_preview(config, [row], limit=2)
    assert [r.school for r in preview.rows] == [schools[2], schools[1]]
    assert preview.team_count == 3


def test_build_preview_respects_polarity() -> None:
    """A lower-is-better stat puts the smallest value first."""
    stat = StatDefinitionFactory.create(higher_is_better=False)
    schools = _teams(stat, [1, 5, 9])
    (row,) = parse_rows([stat.key], ["1"])
    preview = build_preview(RankingConfig(season_id=SEASON), [row])
    assert preview.rows[0].school == schools[0]


def test_build_preview_without_stats_explains() -> None:
    """No rows gives a message rather than an error."""
    assert build_preview(RankingConfig(season_id=SEASON), []).problem


def test_anonymous_is_sent_to_sign_in(client: Client) -> None:
    """Every builder URL redirects anonymous visitors to sign in."""
    config = RankingConfigFactory.create()
    for method, url in (
        ("get", NEW),
        ("post", NEW),
        ("post", PREVIEW),
        ("get", f"/rankings/{config.slug}/edit/"),
        ("post", f"/rankings/{config.slug}/edit/"),
    ):
        response = getattr(client, method)(url)
        assert response.status_code == 302
        assert "login" in response["Location"]


def test_new_page_lists_templates_and_stats(client: Client) -> None:
    """The create page shows templates and the grouped picker."""
    StatDefinitionFactory.create(label="Zebra stat", category="passing")
    response = _login(client).get(NEW)
    assert response.status_code == 200
    body = response.content.decode()
    assert "Start from a template" in body
    assert "Zebra stat" in body
    assert "Passing" in body


def test_template_prefills_rows(client: Client) -> None:
    """``?template=`` starts the builder with that template's stats."""
    from rankings.services.ranking_templates import load_templates

    template = load_templates()[0]
    from stats.services.seed_stat_definitions import seed_stat_definitions

    seed_stat_definitions()
    response = _login(client).get(f"{NEW}?template={template.key}")
    assert response.status_code == 200
    assert response.content.decode().count("data-component-row") == len(
        template.components
    )


def test_unknown_template_is_404(client: Client) -> None:
    """A made-up template key is not found."""
    assert _login(client).get(f"{NEW}?template=nope").status_code == 404


def test_add_and_remove_redraw_without_saving(client: Client) -> None:
    """Add and remove only redraw the form."""
    stat = StatDefinitionFactory.create(label="Alpha")
    other = StatDefinitionFactory.create(label="Beta")
    _login(client)
    added = client.post(
        NEW, {**_options(), "stat": [stat.key], "weight": ["2"], "add_stat": other.key}
    )
    assert added.status_code == 200
    assert added.content.decode().count("data-component-row") == 2
    removed = client.post(
        NEW,
        {
            **_options(),
            "stat": [stat.key, other.key],
            "weight": ["2", "1"],
            "remove_stat": stat.key,
        },
    )
    assert removed.content.decode().count("data-component-row") == 1
    assert RankingConfig.objects.count() == 0


def test_save_creates_ranking_owned_by_member(client: Client) -> None:
    """Saving stores the options and components and opens the ranking."""
    stat = StatDefinitionFactory.create()
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    response = client.post(NEW, {**_options(), "stat": [stat.key], "weight": ["2.5"]})
    config = RankingConfig.objects.get()
    assert response.status_code == 302
    assert response["Location"] == f"/r/{config.slug}/"
    assert config.owner == user
    assert config.config_hash
    (component,) = config.components.all()
    assert (component.stat, component.weight) == (stat, Decimal("2.5"))


def test_save_without_stats_shows_error(client: Client) -> None:
    """A recipe with no stats is not saved."""
    response = _login(client).post(NEW, {**_options(), "weight": []})
    assert response.status_code == 200
    assert "Add at least one stat." in response.content.decode()
    assert RankingConfig.objects.count() == 0


def test_save_bad_conference_rule_shows_error(client: Client) -> None:
    """The cohort and conference rule is explained, not a 500."""
    stat = StatDefinitionFactory.create()
    response = _login(client).post(
        NEW,
        {**_options(cohort="conference"), "stat": [stat.key], "weight": ["1"]},
    )
    assert response.status_code == 200
    assert "Choose a conference." in response.content.decode()
    assert RankingConfig.objects.count() == 0


def test_owner_edit_replaces_components_and_hash(client: Client) -> None:
    """Editing swaps the stats and refreshes the hash."""
    old, new = StatDefinitionFactory.create(), StatDefinitionFactory.create()
    config = RankingConfigFactory.create()
    RankingComponentFactory.create(config=config, stat=old)
    config.refresh_from_db()
    before = config.config_hash
    assert config.owner is not None
    client.login(username=config.owner.username, password=DEFAULT_PASSWORD)
    response = client.post(
        f"/rankings/{config.slug}/edit/",
        {**_options(title="Renamed"), "stat": [new.key], "weight": ["4"]},
    )
    assert response.status_code == 302
    config.refresh_from_db()
    assert config.title == "Renamed"
    assert config.config_hash != before
    assert [c.stat for c in RankingComponent.objects.filter(config=config)] == [new]


def test_edit_permissions(client: Client) -> None:
    """Only the owner may open or post the edit page; staff may not."""
    config = RankingConfigFactory.create()
    url = f"/rankings/{config.slug}/edit/"
    for traits in ({}, {"staff": True}):
        other = _login(Client(), **traits)
        assert other.get(url).status_code == 403
        assert other.post(url, _options()).status_code == 403
    config.refresh_from_db()
    assert config.title != "My ranking"
    assert config.owner is not None
    client.login(username=config.owner.username, password=DEFAULT_PASSWORD)
    assert client.get(url).status_code == 200


def test_edit_unknown_slug_is_404(client: Client) -> None:
    """A slug that does not exist is not found."""
    assert _login(client).get("/rankings/missing/edit/").status_code == 404


def test_preview_returns_top_teams_and_saves_nothing(client: Client) -> None:
    """The preview endpoint draws the top teams and writes nothing."""
    stat = StatDefinitionFactory.create()
    schools = _teams(stat, [1, 9])
    response = _login(client).post(
        PREVIEW, {**_options(title=""), "stat": [stat.key], "weight": ["1"]}
    )
    body = response.content.decode()
    assert response.status_code == 200
    assert body.index(schools[1]) < body.index(schools[0])
    assert "<html" not in body
    assert RankingConfig.objects.count() == 0


def test_preview_reports_problems(client: Client) -> None:
    """Bad options or no stats give a message, not an error page."""
    stat = StatDefinitionFactory.create()
    client = _login(client)
    none = client.post(PREVIEW, _options())
    assert "Add at least one stat." in none.content.decode()
    bad = client.post(
        PREVIEW, {**_options(cohort="conference"), "stat": [stat.key], "weight": ["1"]}
    )
    assert "Choose a conference." in bad.content.decode()


def test_preview_is_get_forbidden(client: Client) -> None:
    """The preview accepts POST only."""
    assert _login(client).get(PREVIEW).status_code == 405


HTMX_HEADERS = {"HX-Request-Type": "partial"}


def _htmx_post(client: Client, data: dict[str, object]) -> str:
    """Post as htmx does for a button swap and return the response body."""
    response = client.post(NEW, data, headers=HTMX_HEADERS)
    assert response.status_code == 200
    assert "HX-Request-Type" in response["Vary"]
    return response.content.decode()


def test_htmx_add_returns_fragment_with_focus_and_status(client: Client) -> None:
    """An htmx add sends the stats section, the preview and a status, not the page."""
    stat = StatDefinitionFactory.create(label="Alpha")
    other = StatDefinitionFactory.create(label="Beta")
    _login(client)
    body = _htmx_post(
        client,
        {**_options(), "stat": [stat.key], "weight": ["2"], "add_stat": other.key},
    )
    assert "<html" not in body
    assert 'id="stats-section"' in body
    assert body.count("data-component-row") == 2
    assert 'id="builder-preview" hx-swap-oob="innerHTML"' in body
    assert "Added Beta. 2 stats in the ranking." in body
    # The "Add a stat" tab stays up and takes focus.
    assert body.count("data-autofocus") == 1
    picker = body.split('id="stat-picker"')[1].split(">")[0]
    assert "data-active" in picker
    add_tab = body.split('data-tab-link="add"')[1].split(">")[0]
    assert "data-autofocus" in add_tab


def test_htmx_remove_focuses_heading_and_announces(client: Client) -> None:
    """An htmx remove drops the row, announces it and focuses the section heading."""
    stat = StatDefinitionFactory.create(label="Alpha")
    other = StatDefinitionFactory.create(label="Beta")
    _login(client)
    body = _htmx_post(
        client,
        {
            **_options(),
            "stat": [stat.key, other.key],
            "weight": ["2", "1"],
            "remove_stat": stat.key,
        },
    )
    assert body.count("data-component-row") == 1
    assert "Removed Alpha. 1 stat in the ranking." in body
    assert "data-autofocus" in body.split('id="stats-title"')[1].split(">")[0]


def test_htmx_add_saves_nothing(client: Client) -> None:
    """An htmx add never writes a ranking."""
    stat = StatDefinitionFactory.create()
    _login(client)
    _htmx_post(client, {**_options(), "add_stat": stat.key})
    assert not RankingConfig.objects.exists()


def test_plain_add_still_draws_whole_page(client: Client) -> None:
    """Without htmx the add button posts the full page, as before."""
    stat = StatDefinitionFactory.create()
    _login(client)
    response = client.post(NEW, {**_options(), "add_stat": stat.key})
    body = response.content.decode()
    assert "<html" in body
    assert "hx-swap-oob" not in body


def test_builder_buttons_are_real_submits_with_htmx_upgrade(client: Client) -> None:
    """Add and remove stay submit buttons (no-JS fallback) that htmx upgrades."""
    stat = StatDefinitionFactory.create()
    _login(client)
    body = client.get(NEW).content.decode()
    assert re.search(r'type="submit"\s+name="add_stat"', body)
    assert f'hx-post="{NEW}"' in body
    assert 'hx-sync="#builder-form:replace"' in body
    # The hidden Save button is still the first submit in the form.
    form = body.split('id="builder-form"')[1]
    assert form.index('value="save"') < form.index('name="add_stat"')
    assert stat.key in body


def _step_attrs(body: str, step: str) -> str:
    """Return the attributes of one step panel's opening tag."""
    return body.split(f'data-step-panel="{step}"')[1].split(">")[0]


@pytest.mark.parametrize(
    ("data", "step"),
    [
        ({"title": ""}, "basics"),
        ({}, "stats"),
        ({"stat": "STAT", "weight": "1", "recency_half_life_weeks": "99"}, "games"),
    ],
)
def test_failed_save_opens_the_step_with_the_problem(
    client: Client, data: dict[str, str], step: str
) -> None:
    """A refused save shows the first step that holds a problem, and marks it."""
    stat = StatDefinitionFactory.create()
    _login(client)
    payload = {**_options(), **data}
    if payload.get("stat") == "STAT":
        payload["stat"] = stat.key
    if step == "basics":
        payload |= {"stat": stat.key, "weight": "1"}
    body = client.post(NEW, payload).content.decode()
    assert "data-active" in _step_attrs(body, step)
    assert 'aria-label="has a problem"' in body


def test_new_page_starts_on_basics_and_template_on_stats(client: Client) -> None:
    """A blank ranking opens on Basics; a template opens on its stats."""
    from rankings.services.ranking_templates import load_templates
    from stats.services.seed_stat_definitions import seed_stat_definitions

    seed_stat_definitions()
    _login(client)
    blank = client.get(NEW).content.decode()
    assert "data-active" in _step_attrs(blank, "basics")
    assert "data-active" not in _step_attrs(blank, "stats")
    filled = client.get(f"{NEW}?template={load_templates()[0].key}").content.decode()
    assert "data-active" in _step_attrs(filled, "stats")


def test_preview_updates_the_strip_and_the_review_summary(client: Client) -> None:
    """The live preview swaps the strip and the Review summary with it."""
    stat = StatDefinitionFactory.create(label="Alpha")
    _login(client)
    body = client.post(
        PREVIEW, {**_options(), "stat": [stat.key], "weight": ["2"]}
    ).content.decode()
    assert 'id="builder-preview-strip" hx-swap-oob="innerHTML"' in body
    assert 'id="builder-summary" hx-swap-oob="innerHTML"' in body
    assert "Alpha 100%" in body


@pytest.mark.parametrize("old_rows", [1, 5])
def test_resaving_does_not_query_once_per_old_row(
    django_assert_num_queries: DjangoAssertNumQueries, old_rows: int
) -> None:
    """Replacing components costs the same however many there were (#885)."""
    config = RankingConfigFactory.create()
    RankingComponentFactory.create_batch(old_rows, config=config)
    config.refresh_from_db()
    owner = config.owner
    assert owner is not None
    rows = [
        ComponentRow(
            stat=StatDefinitionFactory.create(), raw_weight="1", weight=Decimal(1)
        )
    ]
    with django_assert_num_queries(RESAVE_QUERIES):
        save_ranking(config, owner, rows)
