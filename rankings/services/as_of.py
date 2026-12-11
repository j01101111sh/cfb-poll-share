"""Rank teams as of a past week, from game-level stats only.

A season stat is a latest-value snapshot (ADR 0005), so it cannot say what a
team looked like in week 6. This module rebuilds the stat matrix from
``TeamGameStat`` rows instead: it adds up a team's box scores for games that
kicked off **before the cutoff**, the first kickoff of the chosen week. A game
at or after the cutoff changes nothing, and season totals are never read.

- A stat is *available* as of a week when every stored stat it needs is mapped
  from the box score (``stats.services.game_stat_sources``). Derived stats such
  as yards per game work too: ``team.games`` is the number of games counted.
- A stat with no game-level source (for example yards allowed, which CFBD gives
  per season only) is *unavailable*. It is listed, never filled from season
  stats, and left out of the score; the other weights are rescaled.
- Results are cached per config, week and data version, like ``compute_ranking``.

``build_as_of_matrix`` and ``cutoff_for_week`` are plain functions of a season
and a cutoff, so backtests (E9-06) and the model engine (E8-04) can reuse them.
Page requests never call CFBD.
"""

import logging
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import cast

from django.core.cache import cache
from django.db.models import (
    Count,
    DateTimeField,
    DurationField,
    ExpressionWrapper,
    F,
    FloatField,
    Min,
    QuerySet,
    Sum,
    Value,
)
from django.db.models.functions import Cast, Extract, Power

from rankings.models.ranking_config import MissingPolicy, Normalization, RankingConfig
from rankings.services.compute import (
    CACHE_TIMEOUT_SECONDS,
    cohort_team_ids,
    config_components,
    latest_sync_run_id,
    prior_data_version,
    resolve_season,
    team_scope,
)
from rankings.services.formula import parse_formula
from rankings.services.formula_scoring import score_formula
from rankings.services.prior_blend import PriorSetting, blend_inputs
from rankings.services.scoring import (
    ScoringComponent,
    ScoringOptions,
    ScoringResult,
    score_teams,
)
from rankings.services.stage_config import config_specs
from rankings.services.stages import all_stat_keys, score_stages
from stats.models import Game, TeamGameStat, TeamSeason
from stats.services.conference_strength import (
    CONFERENCE_STRENGTH_KEY,
    team_conference_strength,
)
from stats.services.derived_team_stats import EXPRESSIONS, derive_team_stats, input_keys
from stats.services.game_stat_sources import TEAM_GAME_STATS

logger = logging.getLogger(__name__)

CACHE_KEY_VERSION = 1
# Not a box-score stat: the number of games counted for the team.
GAMES_KEY = "team.games"


@dataclass(frozen=True, slots=True)
class AsOfRanking:
    """A ranking as of a cutoff, and which of its stats could be used.

    ``result`` is None when no stat is available. ``unavailable`` lists stat
    keys left out because they have no game-level source. ``games_counted`` is
    the number of games that kicked off before the cutoff and have box scores.
    """

    season: int
    cutoff: datetime
    result: ScoringResult | None
    available: tuple[str, ...]
    unavailable: tuple[str, ...]
    games_counted: int
    from_cache: bool = False


def game_level_keys() -> frozenset[str]:
    """Return the stat keys the box-score sync stores for teams."""
    keys: set[str] = set()
    for target in TEAM_GAME_STATS.values():
        keys.update((target,) if isinstance(target, str) else target)
    return frozenset(keys)


def stored_inputs(key: str) -> set[str]:
    """Return the stored stat keys needed to get ``key`` (itself, if not derived)."""
    expression = EXPRESSIONS.get(key)
    return input_keys(expression) if expression else {key}


def is_available(key: str) -> bool:
    """Return True if ``key`` can be built from box scores or game results.

    Conference strength is read from game results with the cutoff applied, so
    unlike the other game-result stats it can be rewound.
    """
    if key == CONFERENCE_STRENGTH_KEY:
        return True
    return stored_inputs(key) - {GAMES_KEY} <= game_level_keys()


def split_availability(keys: list[str]) -> tuple[list[str], list[str]]:
    """Split ``keys`` into ``(available, unavailable)``, keeping their order."""
    available = [key for key in keys if is_available(key)]
    return available, [key for key in keys if key not in available]


def cutoff_for_week(season: int, season_type: str, week: int) -> datetime | None:
    """Return the first kickoff of a week, or None when it has no dated game.

    Games that kicked off before this moment count; the week's own games do not.
    """
    first = Game.objects.filter(
        season_id=season, season_type=season_type, week=week, start_date__isnull=False
    ).aggregate(first=Min("start_date"))["first"]
    return cast("datetime | None", first)


def recency_weight(cutoff: datetime, half_life_weeks: int) -> Power:
    """Return the SQL weight of a game: 0.5 ** (weeks before ``cutoff`` / half-life)."""
    age = ExpressionWrapper(
        Value(cutoff, output_field=DateTimeField()) - F("game__start_date"),
        output_field=DurationField(),
    )
    weeks = Cast(Extract(age, "epoch"), FloatField()) / Value(
        half_life_weeks * 7 * 24 * 3600.0, output_field=FloatField()
    )
    return Power(
        Value(0.5, output_field=FloatField()), weeks, output_field=FloatField()
    )


def games_played_by_team(
    games: QuerySet[TeamGameStat],
    cutoff: datetime | None,
    half_life_weeks: int | None = None,
) -> dict[int, float]:
    """Return ``{team id: games counted}``; with recency, the sum of game weights.

    A game has one box-score row per stat, so each (team, game) pair is
    collapsed first and the weight is summed once per game.
    """
    if cutoff is None or half_life_weeks is None:
        return {
            row["team_season__team_id"]: float(row["n"])
            for row in games.values("team_season__team_id").annotate(
                n=Count("game", distinct=True)
            )
        }
    half_life = timedelta(weeks=half_life_weeks)
    seen: set[tuple[int, int]] = set()
    counted: defaultdict[int, float] = defaultdict(float)
    for team_id, game_id, kickoff in games.values_list(
        "team_season__team_id", "game_id", "game__start_date"
    ).distinct():
        if (team_id, game_id) not in seen:
            seen.add((team_id, game_id))
            counted[team_id] += 0.5 ** ((cutoff - kickoff) / half_life)
    return dict(counted)


def _box_totals(
    config: RankingConfig,
    season: int,
    stored: set[str],
    stat_keys: list[str],
    cutoff: datetime | None,
    team_ids: set[int] | None = None,
    half_life_weeks: int | None = None,
) -> tuple[dict[int, dict[str, float]], QuerySet[TeamGameStat]]:
    """Return one season's summed box scores per team, and the games they came from.

    With a ``cutoff`` only games that kicked off strictly before it count;
    without one the whole season does (the prior season of a blended ranking).
    ``team_ids`` replaces the config's cohort when given.

    With ``half_life_weeks`` (and a ``cutoff``) each game counts ``0.5 **
    (weeks before the cutoff / half_life_weeks)``: box scores are summed with
    that weight, and ``team.games`` is the sum of the weights, so per-game stats
    become weighted averages (docs/recency-weighting.md).
    """
    games = TeamGameStat.objects.filter(
        team_scope(config, "team_season__", team_ids), game__season_id=season
    )
    if cutoff is not None:
        games = games.filter(game__start_date__lt=cutoff)
    totals: defaultdict[int, dict[str, float]] = defaultdict(dict)
    if cutoff is not None and half_life_weeks is not None:
        total_expr = Sum(F("value") * recency_weight(cutoff, half_life_weeks))
    else:
        total_expr = Sum("value")
    sums = (
        games.filter(stat_definition__key__in=stored - {GAMES_KEY})
        .values("team_season__team_id", "stat_definition__key")
        .annotate(total=total_expr)
    )
    for row in sums:
        totals[row["team_season__team_id"]][row["stat_definition__key"]] = row["total"]
    played = games_played_by_team(games, cutoff, half_life_weeks)
    for team_id, values in totals.items():
        values[GAMES_KEY] = float(played[team_id])
    if CONFERENCE_STRENGTH_KEY in stat_keys:
        # Strictly before the cutoff, like the box scores above.
        strengths = (
            team_conference_strength(season, before=cutoff)
            if cutoff is not None
            else team_conference_strength(season)
        )
        cohort = TeamSeason.objects.filter(
            team_scope(config, "", team_ids), season_id=season, pk__in=strengths.keys()
        ).values_list("team_id", "pk")
        for team_id, team_season_id in cohort:
            totals[team_id][CONFERENCE_STRENGTH_KEY] = strengths[team_season_id]
    return dict(totals), games


def build_as_of_matrix(
    config: RankingConfig, season: int, stat_keys: list[str], cutoff: datetime
) -> tuple[dict[int, dict[str, float | None]], int]:
    """Return ``({team id: {stat key: value}}, games counted)`` as of ``cutoff``.

    Only games with ``start_date`` strictly before ``cutoff`` are read, so
    nothing that happened at or after it can reach the result. Every key in
    ``stat_keys`` must be available (see ``split_availability``).

    A config that blends in the previous season also reads that season's box
    scores in full. They all kicked off before this season began, so they sit
    before any cutoff of this season. The prior weight of a fading blend uses
    each team's games before the cutoff (``docs/prior-season-blend.md``).
    """
    stored: set[str] = set()
    for key in stat_keys:
        stored |= stored_inputs(key)
    totals, games = _box_totals(
        config,
        season,
        stored,
        stat_keys,
        cutoff,
        half_life_weeks=config.recency_half_life_weeks,
    )
    setting = PriorSetting.from_config(config)
    if setting.enabled:
        team_ids = cohort_team_ids(config, season)
        prior, _prior_games = _box_totals(
            config, season - 1, stored, stat_keys, None, team_ids
        )
        # A fading prior weight follows real games played, not recency-weighted ones.
        played = games_played_by_team(games, cutoff)
        totals = blend_inputs(totals, prior, setting, played, stored | set(stat_keys))
    wanted = set(stat_keys)
    matrix: dict[int, dict[str, float | None]] = {}
    for team_id, values in totals.items():
        combined: Mapping[str, float] = {**values, **derive_team_stats(values)}
        matrix[team_id] = {key: combined.get(key) for key in wanted}
    return matrix, games.values("game_id").distinct().count()


def as_of_cache_key(
    config_hash: str,
    season: int,
    cutoff: datetime,
    sync_run_id: int | None,
    prior_run_id: int | None = None,
) -> str:
    """Return the cache key for one recipe, cutoff and data version.

    ``prior_run_id`` is given only by a ranking that blends in the previous
    season (see ``compute.prior_data_version``).
    """
    run = sync_run_id if sync_run_id is not None else 0
    key = (
        f"ranking-asof:v{CACHE_KEY_VERSION}:{config_hash}:{season}"
        f":{cutoff.isoformat()}:{run}"
    )
    return key if prior_run_id is None else f"{key}:prior{prior_run_id}"


def _formula_as_of(
    config: RankingConfig, season: int, cutoff: datetime
) -> tuple[list[str], list[str], ScoringResult | None, int]:
    """Score a formula ranking as of ``cutoff``.

    Returns ``(available, unavailable, result, games counted)``. A formula needs
    every stat it reads: dropping one would change what it means, so when any
    stat has no game-level source nothing is scored and all the unavailable
    stats are listed.
    """
    formula = parse_formula(config.formula)
    available, unavailable = split_availability(list(formula.variables))
    if unavailable:
        return available, unavailable, None, 0
    matrix, games_counted = build_as_of_matrix(
        config, season, list(formula.variables), cutoff
    )
    result = score_formula(matrix, formula, MissingPolicy(config.missing_policy))
    return available, unavailable, result, games_counted


def _staged_as_of(
    config: RankingConfig, season: int, cutoff: datetime
) -> tuple[list[str], list[str], ScoringResult | None, int]:
    """Score a multi-step ranking as of ``cutoff``.

    Like a formula, a graph needs every stat it reads: dropping one would change
    what its stage means. If any stat has no game-level source nothing is scored
    and all the unavailable stats are listed.
    """
    specs = config_specs(config)
    keys = all_stat_keys(specs)
    available, unavailable = split_availability(keys)
    if unavailable:
        return available, unavailable, None, 0
    matrix, games_counted = build_as_of_matrix(config, season, keys, cutoff)
    options = ScoringOptions(
        normalization=Normalization(config.normalization),
        missing_policy=MissingPolicy(config.missing_policy),
    )
    result = score_stages(matrix, specs, options, config.stage_pass)
    return available, unavailable, result, games_counted


def compute_ranking_as_of(
    config: RankingConfig,
    cutoff: datetime,
    *,
    use_cache: bool = True,
    season: int | None = None,
) -> AsOfRanking:
    """Score ``config`` using only games that kicked off before ``cutoff``.

    ``season`` overrides the config's own season, so a backtest (E9-06) can
    apply one recipe to earlier seasons.

    Components with no game-level source are reported in ``unavailable`` and
    left out (a formula ranking is not scored at all if any stat it reads is
    unavailable). The cache key holds the config hash, season, cutoff and latest
    non-status sync run, so a new sync recomputes with no invalidation.
    """
    season = season if season is not None else resolve_season(config)
    run_id = latest_sync_run_id(season)
    key = as_of_cache_key(
        config.config_hash, season, cutoff, run_id, prior_data_version(config, season)
    )
    if use_cache:
        hit = cache.get(key)
        if isinstance(hit, AsOfRanking):
            logger.debug("As-of ranking cache hit for config %s", config.pk)
            return replace(hit, from_cache=True)
    result: ScoringResult | None = None
    games_counted = 0
    if config.is_algebraic or config.is_staged:
        available_keys, unavailable, result, games_counted = (
            _staged_as_of(config, season, cutoff)
            if config.is_staged
            else _formula_as_of(config, season, cutoff)
        )
        usable: list[ScoringComponent] = []
    else:
        components = config_components(config)
        available_keys, unavailable = split_availability([c.key for c in components])
        usable = [c for c in components if c.key in available_keys]
    if usable:
        matrix, games_counted = build_as_of_matrix(
            config, season, available_keys, cutoff
        )
        options = ScoringOptions(
            normalization=Normalization(config.normalization),
            missing_policy=MissingPolicy(config.missing_policy),
        )
        result = score_teams(matrix, usable, options)
    computed = AsOfRanking(
        season=season,
        cutoff=cutoff,
        result=result,
        available=tuple(available_keys),
        unavailable=tuple(unavailable),
        games_counted=games_counted,
    )
    if use_cache:
        cache.set(key, computed, CACHE_TIMEOUT_SECONDS)
    return computed
