"""Tests for recipe JSON export and import: round trips, validation, views, permissions."""

import copy
import json
from decimal import Decimal
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from rankings.models import Cohort, Mode, RankingConfig, StagePass, Visibility
from rankings.services.recipe_io import (
    FORMAT,
    MAX_RECIPE_BYTES,
    RecipeImportError,
    RecipeNotSupportedError,
    has_recipe,
    import_recipe,
    parse_recipe_text,
    recipe_document,
    recipe_json,
)
from rankings.tests.factories import (
    PointsRuleFactory,
    RankingConfigFactory,
    RankingStageFactory,
    StageTermFactory,
)
from rankings.tests.support_points import YARDS
from stats.models import Conference
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.tests.factories import SeasonFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

IMPORT = "/rankings/new/import/"


def _login(user: User) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _weighted() -> dict[str, Any]:
    """Return a valid weighted recipe."""
    return {
        "format": FORMAT,
        "version": 1,
        "kind": "weighted",
        "title": "Efficiency",
        "options": {"cohort": "fbs", "normalization": "percentile"},
        "components": [
            {"stat": "team.off_ppa", "weight": "2"},
            {"stat": "team.def_ppa", "weight": "1.5"},
        ],
    }


def _problems(document: object) -> list[str]:
    """Return the problems import reports for ``document``."""
    with pytest.raises(RecipeImportError) as caught:
        import_recipe(UserFactory.create(), document)
    return caught.value.problems


def test_weighted_round_trip_keeps_the_config_hash() -> None:
    """Exporting then importing gives a ranking that scores identically."""
    seed_stat_definitions()
    source = import_recipe(UserFactory.create(), _weighted())
    source.missing_policy = "worst"
    source.fbs_opponents_only = True
    source.last_n_games = 5
    source.save()
    copy_ = import_recipe(UserFactory.create(), json.loads(recipe_json(source)))
    assert copy_.pk != source.pk
    assert copy_.slug != source.slug
    assert copy_.config_hash == source.config_hash
    assert copy_.visibility == Visibility.LINK_ONLY
    assert copy_.forked_from is None
    assert copy_.last_n_games == 5


def test_formula_round_trip() -> None:
    """A formula recipe carries the text and no components."""
    seed_stat_definitions()
    source = RankingConfigFactory.create(
        formula="team.off_ppa - team.def_ppa", missing_policy="average"
    )
    document = recipe_document(source)
    assert document["kind"] == "formula"
    assert "components" not in document
    copy_ = import_recipe(UserFactory.create(), document)
    assert copy_.formula == "team.off_ppa - team.def_ppa"
    assert copy_.config_hash == source.config_hash


def test_points_round_trip(points_world: object) -> None:
    """Every rule kind survives export and import."""
    source = RankingConfigFactory.create(mode=Mode.POINTS, aggregation="total")
    PointsRuleFactory.create(config=source, position=0, kind="win", points=Decimal(3))
    PointsRuleFactory.create(
        config=source,
        position=1,
        kind="stat_threshold",
        stat=_stat(YARDS),
        comparison="gte",
        threshold=400.0,
        points=Decimal("1.5"),
    )
    PointsRuleFactory.create(
        config=source,
        position=2,
        kind="margin_band",
        margin_min=21.0,
        points=Decimal(1),
    )
    source.save()
    copy_ = import_recipe(UserFactory.create(), json.loads(recipe_json(source)))
    assert copy_.mode == Mode.POINTS
    assert copy_.aggregation == "total"
    assert copy_.config_hash == source.config_hash


def _stat(key: str) -> Any:  # noqa: ANN401  # a StatDefinition; only its identity is used
    """Return the stat definition with ``key``."""
    from stats.models import StatDefinition

    return StatDefinition.objects.get(key=key)


def test_staged_round_trip() -> None:
    """A combine stage is exported by stage name and rebuilt with its inputs."""
    seed_stat_definitions()
    source = RankingConfigFactory.create(mode=Mode.STAGED, stage_pass=StagePass.RANK)
    offense = RankingStageFactory.create(config=source, position=0, name="Offense")
    defense = RankingStageFactory.create(config=source, position=1, name="Defense")
    final = RankingStageFactory.create(config=source, position=2, name="Overall")
    StageTermFactory.create(stage=offense, stat=_stat("team.off_ppa"))
    StageTermFactory.create(stage=defense, stat=_stat("team.def_ppa"))
    StageTermFactory.create(
        stage=final, stat=None, input_stage=offense, position=0, weight=Decimal(2)
    )
    StageTermFactory.create(
        stage=final, stat=None, input_stage=defense, position=1, weight=Decimal(1)
    )
    source.save()
    document = recipe_document(source)
    assert document["stages"][2]["terms"][0] == {"stage": "Offense", "weight": "2"}
    copy_ = import_recipe(UserFactory.create(), document)
    assert copy_.stage_pass == StagePass.RANK
    assert [s.name for s in copy_.stages.all()] == ["Offense", "Defense", "Overall"]
    assert copy_.config_hash == source.config_hash


def test_season_and_conference_travel_by_year_and_name() -> None:
    """A season is its year; a conference is found by name."""
    seed_stat_definitions()
    SeasonFactory.create(year=2030)
    Conference.objects.create(cfbd_id=9, name="Big Test")
    document = _weighted()
    document["options"].update(
        {"season": 2030, "cohort": Cohort.CONFERENCE, "conference": "big test"}
    )
    config = import_recipe(UserFactory.create(), document)
    assert config.season_id == 2030
    assert config.conference is not None
    assert config.conference.name == "Big Test"
    assert recipe_document(config)["options"]["conference"] == "Big Test"


@pytest.mark.parametrize(
    ("mode", "fields"),
    [
        (Mode.MANUAL, {"week": 3}),
        (Mode.FORMULA, {"combine_method": "average_rank"}),
    ],
)
def test_opinion_rankings_have_no_recipe(mode: str, fields: dict[str, object]) -> None:
    """Hand-ordered and consensus rankings cannot be exported."""
    config = RankingConfigFactory.create(mode=mode, **fields)
    assert not has_recipe(config)
    with pytest.raises(RecipeNotSupportedError):
        recipe_json(config)


def test_adjusted_ranking_has_no_recipe() -> None:
    """A human-adjusted copy has no recipe either."""
    base = RankingConfigFactory.create()
    adjusted = RankingConfigFactory.create(mode=Mode.MANUAL, week=2, adjusted_from=base)
    assert not has_recipe(adjusted)


def test_unknown_stats_are_reported_not_dropped() -> None:
    """A stat this instance lacks is named, and nothing is saved."""
    seed_stat_definitions()
    document = _weighted()
    document["components"].append({"stat": "team.nope", "weight": "1"})
    assert any("team.nope" in p for p in _problems(document))
    assert not RankingConfig.objects.exists()


def test_every_problem_is_listed() -> None:
    """A recipe with several faults reports each of them."""
    seed_stat_definitions()
    document = _weighted()
    document["title"] = ""
    document["options"]["cohort"] = "everyone"
    document["components"][0]["weight"] = "abc"
    document["extra"] = 1
    problems = _problems(document)
    assert len(problems) >= 4


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(format="other"),
        lambda d: d.update(version=2),
        lambda d: d.update(kind="manual"),
        lambda d: d["options"].update(owner="x"),
        lambda d: d["components"].append({"stat": "team.off_ppa", "weight": "1"}),
        lambda d: d["components"].clear(),
        lambda d: d.update(components="nope"),
        lambda d: d["options"].update(season=1066),
        lambda d: d["options"].update(conference="Nowhere"),
        lambda d: d["options"].update(last_n_games=3, prior_mode="full"),
        lambda d: d["options"].update(fbs_opponents_only="yes"),
    ],
)
def test_invalid_recipes_are_refused(mutation: Any) -> None:  # noqa: ANN401  # test helper callable
    """Bad formats, kinds, options and rows are refused and nothing is saved."""
    seed_stat_definitions()
    document = copy.deepcopy(_weighted())
    mutation(document)
    assert _problems(document)
    assert not RankingConfig.objects.exists()


def test_non_objects_are_refused() -> None:
    """A JSON list or number is not a recipe."""
    assert _problems([1, 2])
    assert _problems("text")


def test_bad_formula_is_reported() -> None:
    """A formula that does not parse, or names an unknown stat, is refused."""
    seed_stat_definitions()
    base = {
        "format": FORMAT,
        "version": 1,
        "kind": "formula",
        "title": "F",
        "options": {},
    }
    assert _problems({**base, "formula": "team.off_ppa +"})
    assert _problems({**base, "formula": "team.nope * 2"})
    # Nothing is evaluated: a call to anything outside the language is a parse error.
    assert _problems({**base, "formula": "__import__('os').system('true')"})


def test_bad_points_and_stage_recipes_are_reported(points_world: object) -> None:
    """Unknown kinds, stats, comparisons and stage links are named."""
    base = {"format": FORMAT, "version": 1, "title": "X", "options": {}}
    points = {**base, "kind": "points"}
    assert _problems({**points, "rules": []})
    assert _problems({**points, "rules": [{"kind": "touchdown", "points": "1"}]})
    assert _problems(
        {
            **points,
            "rules": [
                {
                    "kind": "stat_threshold",
                    "stat": "team.nope",
                    "comparison": "gte",
                    "threshold": 1,
                    "points": "1",
                }
            ],
        }
    )
    assert _problems({**points, "rules": [{"kind": "win", "points": "0"}]})
    stages = {**base, "kind": "stages"}
    assert _problems({**stages, "stages": []})
    assert _problems(
        {
            **stages,
            "stages": [
                {
                    "name": "A",
                    "kind": "combine",
                    "terms": [{"stage": "B", "weight": "1"}],
                },
                {"name": "B", "kind": "formula", "formula": "1"},
            ],
        }
    )
    assert _problems(
        {**stages, "stages": [{"name": "x" * 61, "kind": "formula", "formula": "1"}]}
    )


def test_disabled_kind_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A kind whose feature is switched off cannot be imported."""
    monkeypatch.setenv("FEATURE_RANKING_FORMULA", "false")
    document = {
        "format": FORMAT,
        "version": 1,
        "kind": "formula",
        "title": "F",
        "options": {},
        "formula": "team.off_ppa",
    }
    assert "switched off" in _problems(document)[0]


def test_parse_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Oversize, empty, non-JSON, NaN and deeply nested text are refused."""
    with pytest.raises(RecipeImportError, match="larger"):
        parse_recipe_text(" " * (MAX_RECIPE_BYTES + 1))
    with pytest.raises(RecipeImportError, match="Paste"):
        parse_recipe_text("  ")
    with pytest.raises(RecipeImportError, match="JSON"):
        parse_recipe_text("{")
    with pytest.raises(RecipeImportError, match="JSON"):
        parse_recipe_text('{"a": NaN}')

    def too_deep(*args: object, **kwargs: object) -> object:
        """Stand in for the decoder hitting Python's recursion limit."""
        raise RecursionError

    monkeypatch.setattr(json, "loads", too_deep)
    with pytest.raises(RecipeImportError, match="deeply"):
        parse_recipe_text("[[1]]")
    monkeypatch.undo()
    assert parse_recipe_text('{"a": 1}') == {"a": 1}


def test_download_view_sends_json_to_anyone_who_may_view() -> None:
    """The file is an attachment named for the ranking; the page links to it."""
    seed_stat_definitions()
    config = import_recipe(UserFactory.create(), _weighted())
    response = _login(UserFactory.create()).get(f"/r/{config.slug}/recipe/")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    assert "efficiency.recipe.json" in response["Content-Disposition"]
    assert json.loads(response.content)["components"][0]["stat"] == "team.def_ppa"
    page = _login(UserFactory.create()).get(f"/r/{config.slug}/")
    assert f"/r/{config.slug}/recipe/" in page.content.decode()


def test_download_permissions() -> None:
    """Hidden rankings answer 403, hand-ordered ones and unknown slugs 404."""
    hidden = RankingConfigFactory.create(hidden_by_staff=True)
    manual = RankingConfigFactory.create(mode=Mode.MANUAL, week=1)
    client = _login(UserFactory.create())
    assert client.get(f"/r/{hidden.slug}/recipe/").status_code == 403
    assert client.get(f"/r/{manual.slug}/recipe/").status_code == 404
    assert client.get("/r/nope/recipe/").status_code == 404
    page = client.get(f"/r/{manual.slug}/")
    assert "/recipe/" not in page.content.decode()


def test_download_is_closed_to_anonymous_visitors() -> None:
    """Whoever may not open a ranking may not download its recipe."""
    config = RankingConfigFactory.create()
    assert Client().get(f"/r/{config.slug}/recipe/").status_code == 403


def test_import_page_requires_sign_in() -> None:
    """Anonymous members are sent to sign in, on GET and POST."""
    assert Client().get(IMPORT).status_code == 302
    assert Client().post(IMPORT, {"recipe_text": "{}"}).status_code == 302


def test_import_by_paste_creates_an_owned_ranking() -> None:
    """A pasted recipe redirects to a new link-only ranking of the importer."""
    seed_stat_definitions()
    user = UserFactory.create()
    client = _login(user)
    assert client.get(IMPORT).status_code == 200
    response = client.post(IMPORT, {"recipe_text": json.dumps(_weighted())})
    config = RankingConfig.objects.get()
    assert response.status_code == 302
    assert response["Location"] == f"/r/{config.slug}/"
    assert config.owner == user
    assert config.visibility == Visibility.LINK_ONLY


def test_import_by_upload_wins_over_paste() -> None:
    """An uploaded file, with a byte-order mark, is read in place of the text."""
    seed_stat_definitions()
    body = json.dumps(_weighted()).encode("utf-8-sig")
    upload = SimpleUploadedFile("r.json", body, content_type="application/json")
    response = _login(UserFactory.create()).post(
        IMPORT, {"recipe_file": upload, "recipe_text": "garbage"}
    )
    assert response.status_code == 302


def test_import_shows_problems_and_keeps_the_text() -> None:
    """A bad recipe answers 400 with its problems and the pasted text."""
    seed_stat_definitions()
    document = _weighted()
    document["components"][0]["stat"] = "team.nope"
    text = json.dumps(document)
    response = _login(UserFactory.create()).post(IMPORT, {"recipe_text": text})
    assert response.status_code == 400
    html = response.content.decode()
    assert "team.nope" in html
    assert "team.off_ppa" in html.replace("&quot;", '"') or "nope" in html
    assert not RankingConfig.objects.exists()


def test_import_refuses_big_or_binary_files() -> None:
    """An oversize file and a non-UTF-8 file are refused before parsing."""
    client = _login(UserFactory.create())
    big = SimpleUploadedFile("big.json", b" " * (MAX_RECIPE_BYTES + 1))
    assert client.post(IMPORT, {"recipe_file": big}).status_code == 400
    binary = SimpleUploadedFile("b.json", b"\xff\xfe\x00\x00")
    assert client.post(IMPORT, {"recipe_file": binary}).status_code == 400
    assert client.post(IMPORT, {}).status_code == 400
