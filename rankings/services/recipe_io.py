"""Export a ranking's recipe as JSON, and import one as a new ranking.

A recipe is the part of a ranking that decides its order: the stats and weights,
the formula, the game-points rules or the stages, plus the options around them.
It carries no owner, slug, visibility or results, so it can be shared in a forum
post or moved to another instance.

Import is strict. The document is size-limited, every key must be known, every
stat must exist on this instance, and each value goes through the same form and
parser the builder uses. A problem is reported, never silently dropped, and
nothing is saved unless the whole recipe is valid. Nothing is ever executed:
formulas go through the safe parser in ``rankings.services.formula``.

Hand-ordered, consensus and human-adjusted rankings are opinions about one week
or about other rankings, so they have no recipe (docs/recipe-json.md).
"""

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import fields
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING, Any, Final

from django import forms

from core.services.features import is_enabled
from rankings.forms.formula_ranking import FormulaRankingForm
from rankings.forms.points_ranking import PointsRankingForm
from rankings.forms.ranking_builder import RankingBuilderForm
from rankings.forms.stage_ranking import StageRankingForm
from rankings.models import (
    Mode,
    OpponentGroup,
    PointsRule,
    RankingConfig,
    RuleKind,
    Visibility,
)
from rankings.services.builder import (
    ComponentRow,
    parse_rows,
    rankable_stats,
    row_errors,
    save_ranking,
)
from rankings.services.formula_builder import save_formula_ranking
from rankings.services.points_scheme import (
    FIELDS as RULE_FIELDS,
)
from rankings.services.points_scheme import (
    MAX_RULES,
    game_stats,
    named_conferences,
    parse_rule_rows,
    save_points_ranking,
)
from rankings.services.points_scheme import (
    row_errors as rule_errors,
)
from rankings.services.rule_conditions import RuleConditions
from rankings.services.rule_inputs import (
    CLOSE_LOSS,
    CONFERENCE_PREFIX,
    RECORD_WINNING,
    condition_inputs,
    parse_conditions,
)
from rankings.services.stage_builder import (
    MAX_TERMS,
    STAGE_KINDS,
    build_specs,
    parse_stage_rows,
    save_stage_ranking,
    saved_rows,
)
from rankings.services.stages import KIND_COMBINE, KIND_FORMULA, MAX_STAGES
from stats.models import Conference, Season

if TYPE_CHECKING:
    from accounts.models import User

logger = logging.getLogger(__name__)

# Identifies the document, so a file of another kind is refused with a clear message.
FORMAT: Final = "cfb-poll-share.ranking-recipe"
# Bump when the shape changes in a way an older reader cannot handle.
FORMAT_VERSION: Final = 1
# Far above a real recipe (a few KB) and far below anything that could strain a request.
MAX_RECIPE_BYTES: Final = 64 * 1024
# Longest stage name the model stores.
MAX_STAGE_NAME = 60

KIND_WEIGHTED: Final = "weighted"
KIND_FORMULA_RANKING: Final = "formula"
KIND_POINTS: Final = "points"
KIND_STAGES: Final = "stages"
KINDS: Final = (KIND_WEIGHTED, KIND_FORMULA_RANKING, KIND_POINTS, KIND_STAGES)

# The feature flag each kind needs; weighted rankings are always available.
_KIND_FEATURES: Final = {
    KIND_FORMULA_RANKING: "ranking_formula",
    KIND_POINTS: "ranking_points",
    KIND_STAGES: "ranking_stages",
}

_SCOPE_OPTIONS: Final = ("season", "cohort", "conference")
_PRIOR_OPTIONS: Final = (
    "prior_mode",
    "prior_weight",
    "prior_decay_games",
    "recency_half_life_weeks",
)
_ADJUST_OPTIONS: Final = ("adjust_penalty", "adjust_home_field")
_FILTER_OPTIONS: Final = ("fbs_opponents_only", "last_n_games", "last_n_reach_back")
# The options each kind's editor offers, and so the only ones a recipe may carry.
_OPTIONS: Final = {
    KIND_WEIGHTED: (
        *_SCOPE_OPTIONS,
        "normalization",
        "missing_policy",
        *_PRIOR_OPTIONS,
        *_FILTER_OPTIONS,
        *_ADJUST_OPTIONS,
    ),
    KIND_FORMULA_RANKING: (
        *_SCOPE_OPTIONS,
        "missing_policy",
        *_PRIOR_OPTIONS,
        *_FILTER_OPTIONS,
        *_ADJUST_OPTIONS,
    ),
    KIND_POINTS: (*_SCOPE_OPTIONS, "aggregation"),
    KIND_STAGES: (
        *_SCOPE_OPTIONS,
        "normalization",
        "missing_policy",
        "stage_pass",
        *_ADJUST_OPTIONS,
    ),
}
# The body key each kind needs.
_BODY_KEY: Final = {
    KIND_WEIGHTED: "components",
    KIND_FORMULA_RANKING: "formula",
    KIND_POINTS: "rules",
    KIND_STAGES: "stages",
}
_BOOLEAN_OPTIONS: Final = frozenset(
    {"fbs_opponents_only", "last_n_reach_back", "adjust_home_field"}
)


class RecipeError(ValueError):
    """Base class for recipe problems."""


class RecipeNotSupportedError(RecipeError):
    """The ranking has no recipe (hand-ordered, consensus or human-adjusted)."""


class RecipeImportError(RecipeError):
    """The document is not a valid recipe; ``problems`` lists everything wrong."""

    def __init__(self, problems: Sequence[str]) -> None:
        """Keep the problems, and make the first one the message."""
        super().__init__(problems[0] if problems else "Invalid recipe.")
        self.problems = list(problems)


def recipe_kind(config: RankingConfig) -> str:
    """Return the recipe kind of ``config``.

    Raises:
        RecipeNotSupportedError: For hand-ordered, consensus and adjusted rankings.
    """
    if config.is_manual or config.is_consensus or config.is_adjusted:
        raise RecipeNotSupportedError(
            "Hand-ordered, consensus and adjusted rankings have no recipe."
        )
    if config.is_points:
        return KIND_POINTS
    if config.is_staged:
        return KIND_STAGES
    return KIND_FORMULA_RANKING if config.is_algebraic else KIND_WEIGHTED


def has_recipe(config: RankingConfig) -> bool:
    """Return whether ``config`` can be exported as a recipe."""
    try:
        recipe_kind(config)
    except RecipeNotSupportedError:
        return False
    return True


def _number_text(value: Decimal) -> str:
    """Return a decimal as plain text without trailing zeros."""
    return f"{value.normalize():f}"


def _option_value(config: RankingConfig, name: str) -> object:
    """Return one option of ``config`` in its JSON form."""
    if name == "season":
        return config.season_id
    if name == "conference":
        return config.conference.name if config.conference is not None else None
    value = getattr(config, name)
    return _number_text(value) if isinstance(value, Decimal) else value


def recipe_document(config: RankingConfig) -> dict[str, Any]:
    """Return ``config``'s recipe as a JSON-ready dict.

    Raises:
        RecipeNotSupportedError: If the ranking has no recipe.
    """
    kind = recipe_kind(config)
    document: dict[str, Any] = {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "kind": kind,
        "title": config.title,
        # The adjustment options are written only when set, so a recipe that
        # does not use them still imports on an older instance.
        "options": {
            name: _option_value(config, name)
            for name in _OPTIONS[kind]
            if name not in _ADJUST_OPTIONS or getattr(config, name)
        },
    }
    if kind == KIND_WEIGHTED:
        document["components"] = [
            {"stat": c.stat.key, "weight": _number_text(c.weight)}
            for c in config.components.select_related("stat")
        ]
    elif kind == KIND_FORMULA_RANKING:
        document["formula"] = config.formula
    elif kind == KIND_POINTS:
        document["rules"] = [
            _rule_json(rule)
            for rule in config.points_rules.select_related("opponent_conference")
        ]
    else:
        document["stages"] = _stages_json(config)
    return document


def _rule_json(rule: PointsRule) -> dict[str, Any]:
    """Return one points rule, leaving out the fields its kind does not use."""
    entry: dict[str, Any] = {"kind": rule.kind, "points": _number_text(rule.points)}
    if rule.stat is not None:
        entry["stat"] = rule.stat.key
    if rule.comparison:
        entry["comparison"] = rule.comparison
    for name in ("threshold", "margin_min", "margin_max"):
        if getattr(rule, name) is not None:
            entry[name] = getattr(rule, name)
    if rule.tier is not None:
        entry["tier"] = rule.tier
    conditions = RuleConditions.from_rule(rule)
    if values := conditions.as_dict():
        # A primary key means nothing on another instance: name the conference.
        if conditions.conference is not None:
            values["conference"] = conditions.conference_name
        entry["conditions"] = values
    return entry


def _condition_cells(
    entry: Mapping[str, Any],
    where: str,
    conferences: Mapping[int, str],
    problems: list[str],
) -> dict[str, str]:
    """Return a rule's tier and conditions as the builder's boxes.

    Import is strict: a condition the builder would ignore (a misspelt value, a
    rank with no poll) is reported, so a recipe never scores differently from
    what it says.
    """
    names = [f.name for f in fields(RuleConditions) if f.compare]
    raw = _mapping(entry.get("conditions", {}), f"{where}.conditions", names, problems)
    given: dict[str, str] = {}
    for name, value in raw.items():
        if name == "winning_record":
            if not isinstance(value, bool):
                problems.append(f"{where}.conditions.{name}: use true or false.")
            elif value:
                given[name] = RECORD_WINNING
        elif name == "conference":
            found = {n.lower(): pk for pk, n in conferences.items()}
            pk = found.get(str(value).lower())
            if pk is None:
                problems.append(f"{where}: unknown conference {value!r}.")
            else:
                given[name] = str(pk)
        elif text := _text(value, f"{where}.conditions.{name}", problems):
            given[name] = text
    group = given.get("group", "")
    if group == OpponentGroup.CONFERENCE:
        group = f"{CONFERENCE_PREFIX}{given.get('conference', '')}"
    cells = condition_inputs(None, RuleConditions())
    cells.update(
        rule_tier=_text(entry.get("tier"), f"{where}.tier", problems),
        rule_result=given.get("result", ""),
        rule_record=given.get("winning_record", ""),
        rule_opponent=group,
        rule_level=given.get("level", ""),
        rule_poll=given.get("poll", ""),
        rule_rank=given.get("rank", ""),
        rule_strength=given.get("strength", ""),
        rule_strength_level=given.get("strength_level", ""),
        rule_venue=given.get("venue", ""),
    )
    if "close_loss" in given:
        cells.update(rule_close=CLOSE_LOSS, rule_close_margin=given["close_loss"])
    _tier, parsed, _errors = parse_conditions(
        cells, str(entry.get("kind")), conferences
    )
    kept = parsed.as_dict()
    for name in given:
        if name not in kept:
            problems.append(f"{where}.conditions.{name}: not a usable value here.")
    return cells


def _stages_json(config: RankingConfig) -> list[dict[str, Any]]:
    """Return the stages in order; a combine term names the stage it reads."""
    rows = saved_rows(config)
    stages: list[dict[str, Any]] = []
    for row in rows:
        entry: dict[str, Any] = {"name": row.name, "kind": row.kind}
        if row.kind == KIND_FORMULA:
            entry["formula"] = row.formula
        else:
            key = "stage" if row.kind == KIND_COMBINE else "stat"
            entry["terms"] = [
                {
                    key: rows[int(term.ref)].name
                    if row.kind == KIND_COMBINE
                    else term.ref,
                    "weight": term.raw_weight,
                }
                for term in row.terms
            ]
        stages.append(entry)
    return stages


def recipe_json(config: RankingConfig) -> str:
    """Return ``config``'s recipe as indented JSON text.

    Raises:
        RecipeNotSupportedError: If the ranking has no recipe.
    """
    return json.dumps(recipe_document(config), indent=2, ensure_ascii=False) + "\n"


def parse_recipe_text(text: str) -> object:
    """Decode recipe JSON, refusing oversize, nested or non-finite documents.

    Raises:
        RecipeImportError: If the text is too large or is not JSON.
    """
    if len(text.encode("utf-8")) > MAX_RECIPE_BYTES:
        raise RecipeImportError(
            [f"The recipe is larger than {MAX_RECIPE_BYTES // 1024} KB."]
        )
    if not text.strip():
        raise RecipeImportError(["Paste a recipe or choose a file."])

    def refuse(constant: str) -> object:
        """Reject NaN and Infinity, which JSON does not define."""
        raise ValueError(constant)

    try:
        return json.loads(text, parse_constant=refuse)
    except RecursionError:
        raise RecipeImportError(["The recipe is nested too deeply."]) from None
    except ValueError as error:
        raise RecipeImportError([f"Not valid JSON: {error}"]) from None


def _text(value: object, where: str, problems: list[str]) -> str:
    """Return a string or number as text (null is blank); report anything else."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    problems.append(f"{where}: use text or a number.")
    return ""


def _mapping(
    value: object, where: str, allowed: Sequence[str], problems: list[str]
) -> dict[str, Any]:
    """Return ``value`` as a dict if it is one with only ``allowed`` keys."""
    if not isinstance(value, dict):
        problems.append(f"{where}: expected an object.")
        return {}
    for key in value:
        if key not in allowed:
            problems.append(f"{where}: unknown field {key!r}.")
    return {k: v for k, v in value.items() if k in allowed}


def _items(
    document: Mapping[str, Any], key: str, limit: int, problems: list[str]
) -> list[Any]:
    """Return the list under ``key`` if it is a list of at most ``limit``."""
    value = document.get(key)
    if not isinstance(value, list):
        problems.append(f"'{key}' must be a list.")
        return []
    if len(value) > limit:
        problems.append(f"'{key}' may hold at most {limit} entries.")
        return []
    return value


def _form_data(
    document: Mapping[str, Any], kind: str, problems: list[str]
) -> dict[str, str]:
    """Return the builder form's POST data for the recipe's title and options."""
    options = _mapping(document.get("options", {}), "options", _OPTIONS[kind], problems)
    data: dict[str, str] = {
        "title": _text(document.get("title"), "title", problems).strip(),
        "visibility": Visibility.LINK_ONLY,
    }
    # An option left out means "the builder's default", as in the editor.
    for name in _OPTIONS[kind]:
        field = RankingConfig._meta.get_field(name)
        default = field.get_default()
        skip = name in options or name in _BOOLEAN_OPTIONS or field.is_relation
        if default is not None and not skip:
            data[name] = str(default)
    for name, value in options.items():
        if name in _BOOLEAN_OPTIONS:
            if not isinstance(value, bool):
                problems.append(f"options.{name}: use true or false.")
            elif value:
                data[name] = "on"
        elif name == "season":
            data[name] = _season(value, problems)
        elif name == "conference":
            data[name] = _conference(value, problems)
        else:
            data[name] = _text(value, f"options.{name}", problems)
    return data


def _season(value: object, problems: list[str]) -> str:
    """Return the season's key (its year), or blank for the current season."""
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, int):
        problems.append("options.season: use a year such as 2025, or null.")
        return ""
    if not Season.objects.filter(pk=value).exists():
        problems.append(f"options.season: this instance has no {value} season.")
        return ""
    return str(value)


def _conference(value: object, problems: list[str]) -> str:
    """Return the conference's key from its name, or blank for none."""
    if value is None:
        return ""
    if not isinstance(value, str):
        problems.append("options.conference: use a conference name, or null.")
        return ""
    conference = Conference.objects.filter(name__iexact=value).first()
    if conference is None:
        problems.append(f"options.conference: unknown conference {value!r}.")
        return ""
    return str(conference.pk)


def _form_for(
    kind: str, data: dict[str, str], extra: Mapping[str, str]
) -> forms.ModelForm[RankingConfig]:
    """Return the bound builder form for ``kind``, to validate the options."""
    data = {**data, **extra}
    if kind == KIND_POINTS:
        return PointsRankingForm(data, instance=RankingConfig(mode=Mode.POINTS))
    if kind == KIND_STAGES:
        return StageRankingForm(data, instance=RankingConfig(mode=Mode.STAGED))
    if kind == KIND_FORMULA_RANKING:
        return FormulaRankingForm(data, instance=RankingConfig())
    return RankingBuilderForm(data, instance=RankingConfig())


def _form_problems(form: forms.ModelForm[RankingConfig]) -> list[str]:
    """Return a form's errors as sentences naming the field."""
    problems: list[str] = []
    for name, errors in form.errors.items():
        label = "" if name == "__all__" else f"{form.fields[name].label or name}: "
        problems.extend(f"{label}{message}" for message in errors)
    return problems


def _weighted_rows(
    document: Mapping[str, Any], problems: list[str]
) -> list[ComponentRow]:
    """Return the weighted recipe's stat rows, reporting unknown stats."""
    keys: list[str] = []
    weights: list[str] = []
    known = {stat.key for stat in rankable_stats()}
    for index, raw in enumerate(_items(document, "components", 50, problems), start=1):
        where = f"components[{index}]"
        entry = _mapping(raw, where, ("stat", "weight"), problems)
        key = entry.get("stat")
        if not isinstance(key, str) or key not in known:
            problems.append(f"{where}: unknown stat {key!r}.")
        elif key in keys:
            problems.append(f"{where}: {key} is listed twice.")
        else:
            keys.append(key)
            weights.append(_text(entry.get("weight"), f"{where}.weight", problems))
    rows = parse_rows(keys, weights)
    problems.extend(row_errors(rows))
    return rows


def _rule_lists(
    document: Mapping[str, Any], problems: list[str]
) -> dict[str, list[str]]:
    """Return the game-points rules as the builder's parallel lists."""
    lists: dict[str, list[str]] = {name: [] for name in RULE_FIELDS}
    known = {stat.key for stat in game_stats()}
    allowed = (
        "kind",
        "points",
        "stat",
        "comparison",
        "threshold",
        "margin_min",
        "margin_max",
        "tier",
        "conditions",
    )
    conferences = named_conferences()
    for index, raw in enumerate(_items(document, "rules", MAX_RULES, problems), 1):
        where = f"rules[{index}]"
        entry = _mapping(raw, where, allowed, problems)
        if entry.get("kind") not in RuleKind.values:
            problems.append(f"{where}: unknown rule kind {entry.get('kind')!r}.")
            continue
        stat = _text(entry.get("stat"), f"{where}.stat", problems)
        if stat and stat not in known:
            problems.append(f"{where}: unknown game stat {stat!r}.")
        cells = {
            "rule_kind": entry["kind"],
            "rule_stat": stat,
            "rule_comparison": _text(
                entry.get("comparison"), f"{where}.comparison", problems
            ),
            "rule_threshold": _text(
                entry.get("threshold"), f"{where}.threshold", problems
            ),
            "rule_min": _text(entry.get("margin_min"), f"{where}.margin_min", problems),
            "rule_max": _text(entry.get("margin_max"), f"{where}.margin_max", problems),
            "rule_points": _text(entry.get("points"), f"{where}.points", problems),
            **_condition_cells(entry, where, conferences, problems),
        }
        for name, cell in cells.items():
            lists[name].append(cell)
    return lists


def _stage_lists(
    document: Mapping[str, Any], problems: list[str]
) -> dict[str, list[str]]:
    """Return the stages as the builder's parallel lists (combine terms by index)."""
    lists: dict[str, list[str]] = {
        name: []
        for name in (
            "stage_kind",
            "stage_name",
            "stage_formula",
            "term_stage",
            "term_ref",
            "term_weight",
        )
    }
    known = {stat.key for stat in rankable_stats()}
    stages = _items(document, "stages", MAX_STAGES, problems)
    names = [s.get("name") if isinstance(s, dict) else None for s in stages]
    for index, raw in enumerate(stages):
        where = f"stages[{index + 1}]"
        entry = _mapping(raw, where, ("name", "kind", "formula", "terms"), problems)
        kind, name = entry.get("kind"), entry.get("name")
        if kind not in STAGE_KINDS:
            problems.append(f"{where}: unknown stage kind {kind!r}.")
            continue
        if not isinstance(name, str) or not 0 < len(name) <= MAX_STAGE_NAME:
            problems.append(f"{where}: name must be 1 to {MAX_STAGE_NAME} characters.")
            continue
        if names.count(name) > 1:
            problems.append(f"{where}: stage name {name!r} is used twice.")
        lists["stage_kind"].append(kind)
        lists["stage_name"].append(name)
        lists["stage_formula"].append(
            _text(entry.get("formula"), f"{where}.formula", problems)
        )
        terms = entry.get("terms", [])
        if kind == KIND_FORMULA:
            if terms:
                problems.append(f"{where}: a formula stage has no terms.")
            continue
        if not isinstance(terms, list) or len(terms) > MAX_TERMS:
            problems.append(f"{where}: 'terms' must be a list of at most {MAX_TERMS}.")
            continue
        ref_key = "stage" if kind == KIND_COMBINE else "stat"
        for t_index, term in enumerate(terms, start=1):
            t_where = f"{where}.terms[{t_index}]"
            t = _mapping(term, t_where, (ref_key, "weight"), problems)
            ref = t.get(ref_key)
            if kind == KIND_COMBINE:
                if ref not in names[:index]:
                    problems.append(
                        f"{t_where}: {ref!r} is not an earlier stage of this recipe."
                    )
                    continue
                ref_text = str(names.index(ref))
            else:
                if not isinstance(ref, str) or ref not in known:
                    problems.append(f"{t_where}: unknown stat {ref!r}.")
                    continue
                ref_text = ref
            lists["term_stage"].append(str(len(lists["stage_kind"]) - 1))
            lists["term_ref"].append(ref_text)
            lists["term_weight"].append(
                _text(t.get("weight"), f"{t_where}.weight", problems)
            )
    return lists


def import_recipe(owner: User, document: object) -> RankingConfig:
    """Validate ``document`` and save it as a new link-only ranking of ``owner``.

    Raises:
        RecipeImportError: With every problem found, when anything is wrong. In
            that case nothing is saved.
    """
    problems: list[str] = []
    if not isinstance(document, dict):
        raise RecipeImportError(["A recipe is one JSON object."])
    if document.get("format") != FORMAT:
        raise RecipeImportError(["This is not a ranking recipe file."])
    version = document.get("version")
    if version != FORMAT_VERSION:
        raise RecipeImportError(
            [
                f"Unsupported recipe version {version!r}; this instance reads {FORMAT_VERSION}."
            ]
        )
    kind = document.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        raise RecipeImportError([f"Unknown recipe kind {kind!r}."])
    feature = _KIND_FEATURES.get(kind)
    if feature is not None and not is_enabled(feature):
        raise RecipeImportError(
            [
                f"This instance has {kind} rankings switched off, so it cannot import one."
            ]
        )
    allowed = {"format", "version", "kind", "title", "options", _BODY_KEY[kind]}
    problems.extend(
        f"Unknown field {key!r} for a {kind} recipe."
        for key in document
        if key not in allowed
    )
    if _BODY_KEY[kind] not in document:
        problems.append(f"A {kind} recipe needs '{_BODY_KEY[kind]}'.")

    data = _form_data(document, kind, problems)
    extra: dict[str, str] = {}
    # Each branch validates its rows now and returns the call that saves them.
    save: Callable[[RankingConfig], RankingConfig]
    if kind == KIND_WEIGHTED:
        component_rows = _weighted_rows(document, problems)
        save = partial(save_ranking, owner=owner, rows=component_rows)
    elif kind == KIND_FORMULA_RANKING:
        extra["formula"] = _text(document.get("formula"), "formula", problems)
        save = partial(save_formula_ranking, owner=owner)
    elif kind == KIND_POINTS:
        rule_rows = parse_rule_rows(_rule_lists(document, problems))
        problems.extend(rule_errors(rule_rows))
        save = partial(save_points_ranking, owner=owner, rows=rule_rows)
    else:
        stage_rows = parse_stage_rows(_stage_lists(document, problems))
        if not problems:
            _specs, graph = build_specs(stage_rows)
            problems.extend(graph)
        save = partial(save_stage_ranking, owner=owner, rows=stage_rows)

    form = _form_for(kind, data, extra)
    if not form.is_valid():
        problems.extend(_form_problems(form))
    if problems:
        raise RecipeImportError(problems)

    config = save(form.instance)
    logger.info(
        "Imported %s recipe as ranking %s for user %s", kind, config.pk, owner.pk
    )
    return config
