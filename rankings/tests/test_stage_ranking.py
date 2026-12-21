"""Tests for multi-step rankings: saving, scoring, builder, permissions, fork, as-of."""

import re
from collections.abc import Callable, Iterable
from datetime import timedelta
from typing import cast

import pytest
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect, QueryDict, StreamingHttpResponse
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import Mode, RankingConfig, RankingStage, StagePass, StageTerm
from rankings.services.as_of import compute_ranking_as_of
from rankings.services.compute import compute_ranking
from rankings.services.config_hash import compute_config_hash
from rankings.services.forking import fork_ranking
from rankings.services.ranking_results import build_results
from rankings.services.stage_builder import (
    StageRow,
    TermRow,
    add_term,
    build_specs,
    build_stage_preview,
    new_stage,
    parse_stage_rows,
    remove_stage,
    remove_term,
    save_stage_ranking,
    saved_rows,
)
from rankings.tests.factories import RankingStageFactory, StageTermFactory
from rankings.tests.support_results import (
    GAME_LEVEL_KEYS,
    Fixture,
    add_game,
    build_ranking,
    week_start,
)
from stats.models import TeamSeasonStat

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

POINTS = "team.pts_test"
ALLOWED = "team.allowed_test"


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    """Start every test with an empty cache, since results are cached by recipe."""
    cache.clear()


def _login(user: User) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _owner(config: RankingConfig) -> User:
    """Return the ranking's owner, which tests always set."""
    assert config.owner is not None
    return cast(User, config.owner)


def offense_defense_rows(
    offense: str = POINTS, defense: str = ALLOWED
) -> list[StageRow]:
    """Return an offense stage, a defense stage and the combining stage."""
    return [
        StageRow(KIND_STATS, "Offense", terms=[TermRow(offense, "1")]),
        StageRow(KIND_STATS, "Defense", terms=[TermRow(defense, "1")]),
        StageRow(KIND_COMBINE, "Overall", terms=[TermRow("0", "1"), TermRow("1", "1")]),
    ]


KIND_STATS = "stats"
KIND_COMBINE = "combine"


def _staged(
    rows: list[StageRow] | None = None,
    keys: tuple[str, str] = (POINTS, ALLOWED),
    **config_fields: object,
) -> Fixture:
    """Build the three-team fixture and turn its ranking into a saved multi-step one."""
    fixture = build_ranking(keys=keys, mode=Mode.STAGED, **config_fields)
    fixture.config.components.all().delete()
    rows = rows or offense_defense_rows(*keys)
    _specs, problems = build_specs(rows)
    assert not problems
    save_stage_ranking(fixture.config, _owner(fixture.config), rows)
    return fixture


def _names(fixture: Fixture, ids: Iterable[int]) -> list[str]:
    """Return the school names for team ids, in order."""
    by_id = {ts.team_id: name for name, ts in fixture.teams.items()}
    return [by_id[i] for i in ids]


def test_saved_stages_are_scored_and_cached() -> None:
    """Offense and defense feed the final stage; a second compute is a cache hit."""
    fixture = _staged()
    computed = compute_ranking(fixture.config)
    assert not computed.from_cache
    result = computed.result
    assert _names(fixture, (s.team_id for s in result.scores)) == [
        "Alpha",
        "Bravo",
        "Charlie",
    ]
    assert [stage.name for stage in result.stages] == ["Offense", "Defense", "Overall"]
    assert compute_ranking(fixture.config).from_cache


def test_stages_are_stored_in_order_with_their_inputs() -> None:
    """The combine stage's terms point at the stages saved before it."""
    fixture = _staged()
    stages = list(fixture.config.stages.all())
    assert [s.name for s in stages] == ["Offense", "Defense", "Overall"]
    inputs = [t.input_stage_id for t in stages[2].terms.all()]
    assert inputs == [stages[0].pk, stages[1].pk]
    assert [r.kind for r in saved_rows(fixture.config)] == [
        KIND_STATS,
        KIND_STATS,
        KIND_COMBINE,
    ]


def test_editing_replaces_the_stages_and_changes_the_hash() -> None:
    """Saving again swaps the graph; any change to it gives a new config hash."""
    fixture = _staged()
    before = compute_config_hash(fixture.config)
    rows = saved_rows(fixture.config)
    rows[2].terms[1].raw_weight = "2"
    build_specs(rows)
    save_stage_ranking(fixture.config, _owner(fixture.config), rows)
    assert RankingStage.objects.filter(config=fixture.config).count() == 3
    assert compute_config_hash(fixture.config) != before
    assert fixture.config.config_hash == compute_config_hash(fixture.config)


def test_pass_mode_and_stage_names_are_part_of_the_hash() -> None:
    """The pass mode and a stage's name are part of the recipe's identity."""
    fixture = _staged()
    base = compute_config_hash(fixture.config)
    fixture.config.stage_pass = StagePass.RANK
    assert compute_config_hash(fixture.config) != base
    fixture.config.stage_pass = StagePass.SCORE
    assert compute_config_hash(fixture.config) == base
    RankingStage.objects.filter(config=fixture.config, position=0).update(name="Attack")
    assert compute_config_hash(fixture.config) != base


def test_rank_pass_mode_scores_by_rank() -> None:
    """The ranking's pass mode reaches the engine."""
    fixture = _staged(stage_pass=StagePass.RANK)
    result = compute_ranking(fixture.config).result
    assert result.scores[0].composite == pytest.approx(3.0)  # rank 1 in both stages


def test_formula_stage_is_saved_canonical_and_scored() -> None:
    """A formula stage keeps the canonical text and feeds the combine stage."""
    rows = [
        StageRow("formula", "Margin", formula="pts_test - allowed_test"),
        StageRow(KIND_STATS, "Offense", terms=[TermRow(POINTS, "1")]),
        StageRow(KIND_COMBINE, "Both", terms=[TermRow("0", "2"), TermRow("1", "1")]),
    ]
    fixture = _staged(rows)
    stage = fixture.config.stages.get(name="Margin")
    assert stage.formula == "(team.pts_test - team.allowed_test)"
    assert stage.terms.count() == 0
    result = compute_ranking(fixture.config).result
    assert _names(fixture, (s.team_id for s in result.scores)) == [
        "Alpha",
        "Bravo",
        "Charlie",
    ]


def test_results_label_the_stage_inputs_and_list_each_stage() -> None:
    """The results table uses the final stage's inputs as its columns."""
    fixture = _staged()
    results = build_results(fixture.config, "", "")
    assert [c.label for c in results.components] == ["Offense", "Defense"]
    assert [c.weight_share for c in results.components] == [0.5, 0.5]
    assert [s.name for s in results.stages] == ["Offense", "Defense", "Overall"]
    assert results.stages[0].rows[0][:2] == (1, "Alpha")
    assert "3 steps" in results.basis
    assert [r.team for r in results.rows] == ["Alpha", "Bravo", "Charlie"]
    assert any("not adjusted for opponent" in w for w in results.warnings)


def test_missing_stats_exclude_the_team_by_default() -> None:
    """A team a stage cannot score is left out and counted as excluded."""
    fixture = _staged()
    stat = fixture.allowed
    TeamSeasonStat.objects.filter(
        stat_definition=stat, team_season=fixture.teams["Charlie"]
    ).delete()
    results = build_results(fixture.config, "", "")
    assert [r.team for r in results.rows] == ["Alpha", "Bravo"]
    assert results.excluded_count == 1


# --- parsing and editing rows -------------------------------------------------


def _post_lists(**lists: list[str]) -> QueryDict:
    """Return a query dict holding ``lists`` as repeated fields."""
    data = QueryDict(mutable=True)
    for name, values in lists.items():
        data.setlist(name, values)
    return data


def test_parse_reads_stages_and_their_terms() -> None:
    """Posted lists become stage rows with terms attached to the right stage."""
    data = _post_lists(
        stage_kind=["stats", "stats", "combine"],
        stage_name=["Offense", "Defense", "Overall"],
        stage_formula=["", "", ""],
        term_stage=["0", "1", "2", "2"],
        term_ref=[POINTS, ALLOWED, "0", "1"],
        term_weight=["1", "2", "1", "1"],
    )
    rows = parse_stage_rows(data)
    assert [(r.kind, r.name, len(r.terms)) for r in rows] == [
        ("stats", "Offense", 1),
        ("stats", "Defense", 1),
        ("combine", "Overall", 2),
    ]
    assert rows[1].terms[0].raw_weight == "2"
    assert [t.ref for t in rows[2].terms] == ["0", "1"]


def test_parse_drops_unknown_kinds_and_keeps_references_straight() -> None:
    """A dropped stage renumbers the references that point past it."""
    data = _post_lists(
        stage_kind=["stats", "bogus", "stats", "combine"],
        stage_name=["A", "X", "B", "Final"],
        stage_formula=["", "", "", ""],
        term_stage=["0", "2", "3", "3", "9", "x"],
        term_ref=[POINTS, ALLOWED, "0", "2", POINTS, POINTS],
        term_weight=["1", "1", "1", "1", "1", "1"],
    )
    rows = parse_stage_rows(data)
    assert [r.name for r in rows] == ["A", "B", "Final"]
    assert [t.ref for t in rows[2].terms] == ["0", "1"]


def test_parse_tolerates_short_lists_and_formula_terms() -> None:
    """Missing cells read as blank and a formula stage takes no terms."""
    data = _post_lists(
        stage_kind=["formula", "stats"],
        stage_name=["F"],
        term_stage=["0", "1"],
        term_ref=["team.x"],
    )
    rows = parse_stage_rows(data)
    assert rows[0].terms == []
    assert rows[1].name == ""
    assert rows[1].terms[0].ref == ""
    assert rows[1].terms[0].raw_weight == ""


def test_parse_limits_stages_and_terms() -> None:
    """A hand-made post cannot exceed the limits."""
    many = _post_lists(
        stage_kind=["stats"] * 9,
        stage_name=[str(i) for i in range(9)],
        stage_formula=[""] * 9,
    )
    assert len(parse_stage_rows(many)) == 6
    terms = _post_lists(
        stage_kind=["stats"],
        stage_name=["A"],
        term_stage=["0"] * 20,
        term_ref=[POINTS] * 20,
        term_weight=["1"] * 20,
    )
    assert len(parse_stage_rows(terms)[0].terms) == 15


def test_add_and_remove_terms_and_stages() -> None:
    """Edits keep stage references pointing at the stages they meant."""
    rows = offense_defense_rows()
    add_term(rows, 0)
    assert len(rows[0].terms) == 2
    remove_term(rows, 0, 1)
    assert len(rows[0].terms) == 1
    add_term(rows, 9)  # ignored
    remove_term(rows, 9, 0)  # ignored
    remove_stage(rows, 0)
    assert [r.name for r in rows] == ["Defense", "Overall"]
    # The input that read Offense is gone; the one that read Defense now reads 0.
    assert [t.ref for t in rows[1].terms] == ["0"]
    remove_stage(rows, 7)  # ignored
    formula = new_stage("formula", 4)
    assert formula is not None
    assert formula.terms == []
    rows.append(formula)
    add_term(rows, 2)  # a formula stage takes no terms
    assert formula.terms == []
    assert new_stage("nope", 1) is None


# --- validation ---------------------------------------------------------------


def _errors(rows: list[StageRow]) -> list[str]:
    """Return every problem found in ``rows``."""
    _specs, problems = build_specs(rows)
    return problems


def test_a_good_graph_has_no_problems() -> None:
    """The offense and defense example validates."""
    _staged()
    assert _errors(offense_defense_rows()) == []


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda rows: rows[0].terms.__setitem__(0, TermRow("team.nope", "1")), "Fix"),
        (lambda rows: rows[0].terms.__setitem__(0, TermRow(POINTS, "abc")), "Fix"),
        (lambda rows: rows[0].terms.append(TermRow(POINTS, "1")), "Fix"),
        (lambda rows: setattr(rows[0], "name", ""), "name"),
        (lambda rows: rows[0].terms.clear(), "Add at least one stat"),
        (lambda rows: rows[2].terms.clear(), "Add an input"),
        (lambda rows: rows[2].terms.__setitem__(0, TermRow("2", "1")), "Fix"),
        (lambda rows: rows[2].terms.__setitem__(0, TermRow("", "1")), "Fix"),
        (lambda rows: rows[2].terms.pop(), "feeds no later stage"),
        (lambda rows: setattr(rows[1], "name", "offense"), "different"),
    ],
)
def test_bad_rows_are_reported(
    mutate: Callable[[list[StageRow]], object], message: str
) -> None:
    """Unknown stats, bad weights, duplicates, forward references and orphans are named."""
    _staged()
    rows = offense_defense_rows()
    mutate(rows)
    assert any(message in problem for problem in _errors(rows))


def test_formula_problems_are_named() -> None:
    """An empty formula, a parse error and an unknown stat are all reported."""
    _staged()
    for text, message in (
        ("", "Enter a formula"),
        ("pts_test +", "Stage 1"),
        ("not_a_stat", "Unknown stat"),
    ):
        rows = offense_defense_rows()
        rows[0] = StageRow("formula", "Offense", formula=text)
        assert any(message in problem for problem in _errors(rows)), text


def test_unused_stage_and_too_few_stages_are_rejected() -> None:
    """Every stage must feed a later one, and there must be at least two."""
    _staged()
    assert "at least two stages" in _errors(offense_defense_rows()[:1])[0]
    rows = offense_defense_rows()
    rows[2].terms = [TermRow("0", "1")]
    assert any("feeds no later stage" in p for p in _errors(rows))


def test_preview_shows_the_final_order_and_each_stage() -> None:
    """The preview carries the top teams of every stage."""
    fixture = _staged()
    preview = build_stage_preview(fixture.config, offense_defense_rows())
    assert [r.school for r in preview.rows] == ["Alpha", "Bravo", "Charlie"]
    assert [s.name for s in preview.stages] == ["Offense", "Defense", "Overall"]
    assert preview.stages[1].rows[0].school == "Alpha"
    broken = build_stage_preview(fixture.config, offense_defense_rows()[:1])
    assert broken.problem


# --- the builder pages ---------------------------------------------------------


def _form(fixture: Fixture, **extra: object) -> dict[str, object]:
    """Return a valid save post for the offense and defense example."""
    data: dict[str, object] = {
        "title": "Offense and defense",
        "season": str(fixture.config.season_id),
        "cohort": "fbs",
        "conference": "",
        "normalization": "zscore",
        "missing_policy": "exclude",
        "stage_pass": StagePass.SCORE,
        "visibility": "link_only",
        "stage_kind": ["stats", "stats", "combine"],
        "stage_name": ["Offense", "Defense", "Overall"],
        "stage_formula": ["", "", ""],
        "term_stage": ["0", "1", "2", "2"],
        "term_ref": [POINTS, ALLOWED, "0", "1"],
        "term_weight": ["1", "1", "1", "1"],
        "action": "save",
    }
    data.update(extra)
    return data


def test_create_edit_and_view() -> None:
    """A member builds, opens and edits a multi-step ranking from the pages."""
    fixture = build_ranking(keys=(POINTS, ALLOWED))
    owner = UserFactory.create()
    client = _login(owner)
    assert client.get("/rankings/new/stages/").status_code == 200
    response = client.post("/rankings/new/stages/", _form(fixture))
    assert isinstance(response, HttpResponseRedirect)
    config = RankingConfig.objects.get(title="Offense and defense")
    assert config.is_staged
    assert config.owner == owner
    assert response.url == f"/r/{config.slug}/"
    page = client.get(f"{response.url}?tab=recipe")
    assert page.status_code == 200
    body = page.content.decode()
    assert "Multi-step" in body
    results = client.get(response.url).content.decode()
    assert "Stage by stage" in results
    assert "Offense" in body
    edit = client.get(f"/rankings/{config.slug}/stages/")
    assert edit.status_code == 200
    assert "Overall" in edit.content.decode()
    again = client.post(
        f"/rankings/{config.slug}/stages/",
        _form(fixture, title="Renamed", stage_pass=StagePass.RANK),
    )
    assert again.status_code == 302
    config.refresh_from_db()
    assert (config.title, config.stage_pass) == ("Renamed", StagePass.RANK)
    assert StageTerm.objects.filter(stage__config=config).count() == 4


def test_the_default_editor_link_leads_to_the_stage_editor() -> None:
    """The edit link of a multi-step ranking points at its own editor."""
    fixture = _staged()
    assert fixture.config.editor_route == "rankings:edit_stages"
    client = _login(_owner(fixture.config))
    assert (
        client.get(f"/rankings/{fixture.config.slug}/edit/").headers["Location"]
        == f"/rankings/{fixture.config.slug}/stages/"
    )


def test_a_graph_with_a_cycle_is_not_saved() -> None:
    """A stage that reads itself or a later stage is refused with a message."""
    fixture = build_ranking(keys=(POINTS, ALLOWED))
    client = _login(UserFactory.create())
    bad = _form(fixture, term_ref=[POINTS, ALLOWED, "2", "3"])
    response = client.post("/rankings/new/stages/", bad)
    assert response.status_code == 200
    assert b"Fix the highlighted terms" in response.content
    assert RankingConfig.objects.filter(mode=Mode.STAGED).count() == 0


def test_buttons_edit_the_page_without_saving() -> None:
    """Add and remove buttons redraw the form, keeping what was typed."""
    fixture = build_ranking(keys=(POINTS, ALLOWED))
    client = _login(UserFactory.create())
    url = "/rankings/new/stages/"
    base = _form(fixture)
    added = client.post(url, {**base, "add_stage": "formula"})
    assert added.status_code == 200
    assert b"Stage 4" in added.content
    assert added.content.count(b"data-stage-row") == 4
    removed = client.post(url, {**base, "remove_stage": "0"})
    assert removed.content.count(b"data-stage-row") == 2
    term = client.post(url, {**base, "add_term": "0"})
    assert term.content.count(b'name="term_weight"') == 5
    gone = client.post(url, {**base, "remove_term": "0:0"})
    assert gone.content.count(b'name="term_weight"') == 3
    unknown = client.post(url, {**base, "add_stage": "bogus"})
    assert unknown.content.count(b"data-stage-row") == 3
    assert RankingConfig.objects.filter(mode=Mode.STAGED).count() == 0


def test_full_page_offers_no_more_stages() -> None:
    """At the stage limit the add menu is replaced by a note."""
    fixture = build_ranking(keys=(POINTS, ALLOWED))
    client = _login(UserFactory.create())
    data = _form(
        fixture,
        stage_kind=["stats"] * 6,
        stage_name=[str(i) for i in range(6)],
        stage_formula=[""] * 6,
        term_stage=[],
        term_ref=[],
        term_weight=[],
        add_stage="stats",
    )
    response = client.post("/rankings/new/stages/", data)
    assert b"the most a ranking holds" in response.content


def test_preview_endpoint() -> None:
    """The live preview scores the posted graph, or says what is wrong."""
    fixture = build_ranking(keys=(POINTS, ALLOWED))
    client = _login(UserFactory.create())
    ok = client.post("/rankings/preview/stages/", _form(fixture, title=""))
    assert ok.status_code == 200
    assert b"Alpha" in ok.content
    assert b"Defense" in ok.content
    bad = client.post("/rankings/preview/stages/", _form(fixture, cohort="conference"))
    assert b"Choose a conference" in bad.content
    assert client.get("/rankings/preview/stages/").status_code == 405
    assert Client().post("/rankings/preview/stages/", {}).status_code == 302


def test_only_the_owner_may_edit() -> None:
    """Other members, staff and anonymous visitors cannot open or post the editor."""
    fixture = _staged()
    url = f"/rankings/{fixture.config.slug}/stages/"
    assert Client().get(url).status_code == 302
    assert _login(UserFactory.create()).get(url).status_code == 403
    staff = _login(UserFactory.create(staff=True))
    assert staff.get(url).status_code == 403
    assert staff.post(url, _form(fixture)).status_code == 403
    assert _login(_owner(fixture.config)).get(url).status_code == 200


def test_other_modes_have_no_stage_editor() -> None:
    """A weighted ranking is not editable through the multi-step editor."""
    fixture = build_ranking()
    owner = _login(_owner(fixture.config))
    assert owner.get(f"/rankings/{fixture.config.slug}/stages/").status_code == 404
    assert owner.get("/rankings/nope/stages/").status_code == 404


def test_viewing_exporting_and_the_gallery() -> None:
    """Members open it by link; it exports and appears in the gallery."""
    fixture = _staged(visibility="instance_public")
    slug = fixture.config.slug
    assert Client().get(f"/r/{slug}/").status_code == 302
    client = _login(UserFactory.create())
    assert client.get(f"/r/{slug}/").status_code == 200
    csv = client.get(f"/r/{slug}/export/?format=csv")
    assert isinstance(csv, StreamingHttpResponse)
    text = b"".join(cast("Iterable[bytes]", csv.streaming_content)).decode()
    assert "Alpha" in text
    assert "stage:0" in text
    gallery = client.get("/rankings/", {"tab": "all"}).content
    assert b"Multi-step" in gallery
    assert reverse("rankings:new_stages").encode() in client.get("/rankings/").content


def test_fork_copies_the_graph_and_keeps_the_hash() -> None:
    """A fork has its own stages whose inputs point at its own copies."""
    fixture = _staged()
    other = UserFactory.create()
    fork = fork_ranking(other, fixture.config)
    assert fork.config_hash == fixture.config.config_hash
    stages = list(fork.stages.all())
    assert [s.name for s in stages] == ["Offense", "Defense", "Overall"]
    assert {t.input_stage_id for t in stages[2].terms.all()} == {
        stages[0].pk,
        stages[1].pk,
    }
    assert fork.stage_pass == fixture.config.stage_pass
    # Editing the fork leaves the original untouched.
    rows = saved_rows(fork)
    rows[2].terms[0].raw_weight = "3"
    build_specs(rows)
    save_stage_ranking(fork, other, rows)
    assert fork.config_hash != fixture.config.config_hash
    assert compute_config_hash(fixture.config) == fixture.config.config_hash


# --- as of a past week --------------------------------------------------------


def test_as_of_uses_only_games_before_the_cutoff() -> None:
    """A later game never changes an as-of multi-step ranking."""
    rows = offense_defense_rows(*GAME_LEVEL_KEYS)
    fixture = _staged(rows, keys=GAME_LEVEL_KEYS)
    add_game(
        fixture,
        1,
        week_start(1),
        {"Alpha": (500.0, 0.0), "Bravo": (400.0, 1.0), "Charlie": (300.0, 2.0)},
    )
    cutoff = week_start(2)
    before = compute_ranking_as_of(fixture.config, cutoff, use_cache=False)
    add_game(fixture, 2, cutoff, {"Charlie": (9000.0, 0.0)})
    add_game(fixture, 3, cutoff + timedelta(days=7), {"Charlie": (9000.0, 0.0)})
    after = compute_ranking_as_of(fixture.config, cutoff, use_cache=False)
    assert before.result is not None
    assert after.result == before.result
    assert _names(fixture, (s.team_id for s in before.result.scores)) == [
        "Alpha",
        "Bravo",
        "Charlie",
    ]
    assert before.unavailable == ()


def test_as_of_with_a_stat_that_has_no_game_level_source_scores_nothing() -> None:
    """A graph cannot drop a stat, so it lists the unavailable ones instead."""
    fixture = _staged()  # pts_test and allowed_test are not box-score stats
    add_game(fixture, 1, week_start(1), {"Alpha": (1.0, 1.0)})
    computed = compute_ranking_as_of(fixture.config, week_start(2), use_cache=False)
    assert computed.result is None
    assert set(computed.unavailable) == {POINTS, ALLOWED}


def test_a_term_reads_a_stat_or_an_earlier_stage_never_both() -> None:
    """The database refuses a term with both or neither, and clean() guards the rest."""
    stage = RankingStageFactory.create()
    other = RankingStageFactory.create()  # a stage of a different ranking
    with pytest.raises(IntegrityError), transaction.atomic():
        StageTermFactory.create(stage=stage, input_stage=stage)
    with pytest.raises(IntegrityError), transaction.atomic():
        StageTermFactory.create(stage=stage, stat=None)
    term = StageTermFactory.build(stage=stage, stat=None, input_stage=other)
    with pytest.raises(ValidationError, match="same ranking"):
        term.clean()
    plain = StageTermFactory.create(stage=stage)
    plain.clean()
    assert plain.stat is not None
    assert str(plain) == f"{plain.stat.key} x 1"
    assert str(stage) == stage.name
    chained = StageTermFactory.build(stage=other, stat=None, input_stage=other)
    assert chained.label == other.name


HTMX_HEADERS = {"HX-Request-Type": "partial"}


def test_htmx_buttons_return_fragment_with_focus_and_status() -> None:
    """Htmx edits send the stages section, preview and status, with focus set."""
    fixture = build_ranking(keys=(POINTS, ALLOWED))
    client = _login(UserFactory.create())
    url = "/rankings/new/stages/"
    base = _form(fixture)

    added = client.post(url, {**base, "add_stage": "formula"}, headers=HTMX_HEADERS)
    body = added.content.decode()
    assert "<html" not in body
    assert "HX-Request-Type" in added["Vary"]
    assert 'id="stages-section"' in body
    assert 'id="stages-preview" hx-swap-oob="innerHTML"' in body
    assert body.count("data-stage-row") == 4
    assert "Added a " in body.split('id="builder-status"')[1]
    # The new stage's name field takes focus.
    assert body.count("data-autofocus") == 1
    assert "stage-name-3" in body.split("data-autofocus")[0].rsplit("<input", 1)[1]

    term = client.post(url, {**base, "add_term": "0"}, headers=HTMX_HEADERS)
    tbody = term.content.decode()
    assert tbody.count("data-autofocus") == 1
    assert "term-ref-0-1" in tbody.split("data-autofocus")[0].rsplit("<select", 1)[1]
    assert "Added a term to stage 1." in tbody

    removed = client.post(url, {**base, "remove_stage": "0"}, headers=HTMX_HEADERS)
    rbody = removed.content.decode()
    assert rbody.count("data-stage-row") == 2
    assert "Removed stage 1." in rbody
    assert "data-autofocus" in rbody.split('id="stages-title"')[1].split(">")[0]

    gone = client.post(url, {**base, "remove_term": "0:0"}, headers=HTMX_HEADERS)
    assert "Removed term 1 of stage 1." in gone.content.decode()
    assert RankingConfig.objects.filter(mode=Mode.STAGED).count() == 0


def test_stage_buttons_are_submit_buttons_with_htmx_upgrade() -> None:
    """Add and remove stay real submit buttons that htmx upgrades; Save is first."""
    fixture = build_ranking(keys=(POINTS, ALLOWED))
    client = _login(UserFactory.create())
    body = client.post(
        "/rankings/new/stages/", {**_form(fixture), "add_stage": "bogus"}
    )
    html = body.content.decode()
    assert "<html" in html
    for name in ("add_stage", "remove_stage", "add_term", "remove_term"):
        assert re.search(rf'type="submit"\s+name="{name}"', html), name
    assert html.count('hx-post="/rankings/new/stages/"') >= 4
    assert 'hx-sync="#stages-form:replace"' in html
    form = html.split('id="stages-form"')[1]
    assert form.index('value="save"') < form.index('name="add_stage"')
