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
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cache as memoize
from typing import cast

from django.core.cache import cache
from django.db.models import (
    Count,
    DateTimeField,
    DurationField,
    ExpressionWrapper,
    F,
    FloatField,
    Max,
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
    data_versions,
    resolve_season,
    team_scope,
)
from rankings.services.formula import parse_formula
from rankings.services.formula_scoring import score_formula
from rankings.services.game_filter import (
    GameFilter,
    GameRef,
    fbs_opponent_q,
    select_window,
)
from rankings.services.prior_blend import PriorSetting, blend_inputs
from rankings.services.scoring import (
    ScoringComponent,
    ScoringOptions,
    ScoringResult,
    score_teams,
)
from rankings.services.stage_config import config_specs
from rankings.services.stages import StageSpec, all_stat_keys, score_stages
from stats.models import Game, TeamGameStat, TeamSeason
from stats.services.conference_strength import (
    CONFERENCE_STRENGTH_KEY,
    team_conference_strength,
)
from stats.services.derived_team_stats import (
    EXPRESSIONS,
    derive_team_stats,
    evaluate,
    input_keys,
)
from stats.services.game_efficiency import EFFICIENCY_KEYS, GAME_RATE_EXPRESSIONS
from stats.services.game_stat_sources import TEAM_GAME_STATS
from stats.services.opponent_adjusted import (
    ADJUSTED_KEYS,
    adjusted_team_stats,
    required_inputs,
)

logger = logging.getLogger(__name__)

CACHE_KEY_VERSION = 1
# Yards inputs of the first adjusted stats, which need no availability check.
LONG_STANDING_INPUTS = frozenset(
    {"team.total_yards", "team.passing_yards", "team.rushing_yards"}
)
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
    cutoff: datetime | None
    result: ScoringResult | None
    available: tuple[str, ...]
    unavailable: tuple[str, ...]
    games_counted: int
    from_cache: bool = False


def stored_efficiency_keys() -> frozenset[str]:
    """Return the efficiency count keys some game has stored (#578).

    The data decides, not the ``FEATURE_GAME_EFFICIENCY`` switch: the switch
    only starts or stops the sync, so a model that reads these stats keeps
    scoring after the switch is turned off.
    """
    return frozenset(
        TeamGameStat.objects.filter(stat_definition__key__in=EFFICIENCY_KEYS)
        .values_list("stat_definition__key", flat=True)
        .distinct()
    )


def game_level_keys() -> frozenset[str]:
    """Return the stat keys the game-level syncs store for teams.

    Efficiency counts (``game_efficiency``) are included once some game has
    them.
    """
    keys: set[str] = set()
    for target in TEAM_GAME_STATS.values():
        keys.update((target,) if isinstance(target, str) else target)
    return frozenset(keys | stored_efficiency_keys())


def stored_inputs(key: str) -> set[str]:
    """Return the stored stat keys needed to get ``key`` (itself, if not derived).

    A season rate with game-level counts behind it (PPA, success rate, havoc)
    is replaced by those counts, whether ``key`` is the rate or a stat derived
    from it such as net PPA.
    """
    expression = EXPRESSIONS.get(key)
    inputs = input_keys(expression) if expression else {key}
    expanded: set[str] = set()
    for item in inputs:
        rate = GAME_RATE_EXPRESSIONS.get(item)
        expanded |= input_keys(rate) if rate else {item}
    return expanded


def with_game_rates(values: Mapping[str, float]) -> dict[str, float]:
    """Return ``values`` plus each efficiency rate its summed counts give.

    A rate is left out when a count is missing or its divisor is zero.
    """
    combined = dict(values)
    for key, expression in GAME_RATE_EXPRESSIONS.items():
        rate = evaluate(expression, values)
        if rate is not None:
            combined[key] = rate
    return combined


def is_available(
    key: str,
    *,
    filtered: bool = False,
    game_keys: Callable[[], frozenset[str]] | None = None,
) -> bool:
    """Return True if ``key`` can be built from box scores or game results.

    Conference strength and the opponent-adjusted stats are read from game
    results with the cutoff applied, so unlike the other game-result stats they
    can be rewound. They cannot follow a game filter (FBS-only or last N), so
    with ``filtered`` they are unavailable. ``game_keys`` lets a caller that
    checks many keys read ``game_level_keys`` once.
    """
    game_keys = game_keys or game_level_keys
    if key == CONFERENCE_STRENGTH_KEY:
        return not filtered
    if key in ADJUSTED_KEYS:
        # The original eight were always offered; the rest need their box
        # scores (or efficiency counts) to have been synced.
        needed = set(required_inputs(key)) - LONG_STANDING_INPUTS
        return not filtered and (not needed or needed <= game_keys())
    return stored_inputs(key) - {GAMES_KEY} <= game_keys()


def split_availability(
    keys: list[str], *, filtered: bool = False
) -> tuple[list[str], list[str]]:
    """Split ``keys`` into ``(available, unavailable)``, keeping their order."""
    # Read at most once, and only if some key needs it.
    game_keys = memoize(game_level_keys)
    available = [
        key for key in keys if is_available(key, filtered=filtered, game_keys=game_keys)
    ]
    return available, [key for key in keys if key not in available]


def cutoff_for_week(season: int, season_type: str, week: int) -> datetime | None:
    """Return the first kickoff of a week, or None when it has no dated game.

    Games that kicked off before this moment count; the week's own games do not.
    """
    first = Game.objects.filter(
        season_id=season, season_type=season_type, week=week, start_date__isnull=False
    ).aggregate(first=Min("start_date"))["first"]
    return cast("datetime | None", first)


def cutoffs_by_week(season: int) -> dict[tuple[str, int], datetime]:
    """Return ``cutoff_for_week`` for every week with a dated game, in one query."""
    rows = (
        Game.objects.filter(season_id=season, start_date__isnull=False)
        .values("season_type", "week")
        .order_by()
        .annotate(first=Min("start_date"))
    )
    return {(row["season_type"], row["week"]): row["first"] for row in rows}


def recency_reference(
    config: RankingConfig, season: int, cutoff: datetime | None
) -> datetime | None:
    """Return the moment game ages are counted from, or None without recency.

    An as-of ranking counts from its cutoff. A season-to-date ranking (no
    cutoff) counts from its latest kickoff, so the newest game has full weight.
    None also when no game has been played.
    """
    if config.recency_half_life_weeks is None:
        return None
    if cutoff is not None:
        return cutoff
    latest = _team_games(config, season, None).aggregate(
        latest=Max("game__start_date")
    )["latest"]
    return cast("datetime | None", latest)


def recency_factor(
    reference: datetime, kickoff: datetime, half_life_weeks: int
) -> float:
    """Return the weight of a game: 0.5 ** (weeks before ``reference`` / half-life)."""
    return float(0.5 ** ((reference - kickoff) / timedelta(weeks=half_life_weeks)))


def recency_weight(reference: datetime, half_life_weeks: int) -> Power:
    """Return ``recency_factor`` as a SQL expression over ``game__start_date``."""
    age = ExpressionWrapper(
        Value(reference, output_field=DateTimeField()) - F("game__start_date"),
        output_field=DurationField(),
    )
    weeks = Cast(Extract(age, "epoch"), FloatField()) / Value(
        half_life_weeks * 7 * 24 * 3600.0, output_field=FloatField()
    )
    return Power(
        Value(0.5, output_field=FloatField()), weeks, output_field=FloatField()
    )


def weighted_games(
    games: QuerySet[TeamGameStat], reference: datetime, half_life_weeks: int
) -> dict[int, float]:
    """Return ``{team id: sum of game weights}``.

    A game has one box-score row per stat, so each (team, game) pair is
    collapsed first and weighed once.
    """
    counted: defaultdict[int, float] = defaultdict(float)
    for team_id, _game_id, kickoff in (
        games.filter(game__start_date__isnull=False)
        .values_list("team_season__team_id", "game_id", "game__start_date")
        .distinct()
    ):
        counted[team_id] += recency_factor(reference, kickoff, half_life_weeks)
    return dict(counted)


def raw_games_played(games: QuerySet[TeamGameStat]) -> dict[int, float]:
    """Return ``{team id: games counted}`` with every game weighing one."""
    return {
        row["team_season__team_id"]: float(row["n"])
        for row in games.values("team_season__team_id").annotate(
            n=Count("game", distinct=True)
        )
    }


def _team_games(
    config: RankingConfig,
    season: int,
    cutoff: datetime | None,
    team_ids: set[int] | None = None,
) -> QuerySet[TeamGameStat]:
    """Return the box-score rows that may count: one season, before ``cutoff``.

    With a ``cutoff`` only games that kicked off strictly before it count;
    without one the whole season does. ``team_ids`` replaces the config's cohort
    when given. The FBS-only option is applied here, so every read honors it.
    """
    games = TeamGameStat.objects.filter(
        team_scope(config, "team_season__", team_ids), game__season_id=season
    )
    if cutoff is not None:
        games = games.filter(game__start_date__lt=cutoff)
    if config.fbs_opponents_only:
        games = games.filter(fbs_opponent_q())
    return games


def _conference_strengths(
    config: RankingConfig,
    season: int,
    cutoff: datetime | None,
    totals: dict[int, dict[str, float]],
    team_ids: set[int] | None,
) -> None:
    """Add each team's conference strength to ``totals``, using games before ``cutoff``."""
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


def _adjusted_stats(
    config: RankingConfig,
    season: int,
    cutoff: datetime | None,
    stat_keys: list[str],
    totals: dict[int, dict[str, float]],
    team_ids: set[int] | None,
) -> None:
    """Add each team's opponent-adjusted stats to ``totals``, from games before ``cutoff``."""
    adjusted = adjusted_team_stats(
        season,
        sorted(set(stat_keys) & ADJUSTED_KEYS),
        before=cutoff,
        options=config.adjust_options,
    )
    cohort = TeamSeason.objects.filter(
        team_scope(config, "", team_ids), season_id=season, pk__in=adjusted.keys()
    ).values_list("team_id", "pk")
    for team_id, team_season_id in cohort:
        totals[team_id].update(adjusted[team_season_id])


def _box_totals(
    config: RankingConfig,
    season: int,
    stored: set[str],
    stat_keys: list[str],
    cutoff: datetime | None,
    team_ids: set[int] | None = None,
    reference: datetime | None = None,
) -> tuple[dict[int, dict[str, float]], int]:
    """Return one season's summed box scores per team, and the games counted.

    With a ``cutoff`` only games that kicked off strictly before it count;
    without one the whole season does (the prior season of a blended ranking).
    ``team_ids`` replaces the config's cohort when given.

    With a ``reference`` (recency weighting) each game counts ``0.5 ** (weeks
    before the reference / half-life)``: box scores are summed with that weight
    and ``team.games`` is the sum of the weights, so per-game stats become
    weighted averages (docs/recency-weighting.md).
    """
    games = _team_games(config, season, cutoff, team_ids)
    totals: defaultdict[int, dict[str, float]] = defaultdict(dict)
    half_life = config.recency_half_life_weeks
    if reference is not None and half_life is not None:
        total_expr = Sum(F("value") * recency_weight(reference, half_life))
    else:
        total_expr = Sum("value")
    sums = (
        games.filter(stat_definition__key__in=stored - {GAMES_KEY})
        .values("team_season__team_id", "stat_definition__key")
        .annotate(total=total_expr)
    )
    for row in sums:
        totals[row["team_season__team_id"]][row["stat_definition__key"]] = row["total"]
    if reference is not None and half_life is not None:
        played = weighted_games(games, reference, half_life)
    else:
        played = raw_games_played(games)
    for team_id, values in totals.items():
        values[GAMES_KEY] = float(played[team_id])
    if CONFERENCE_STRENGTH_KEY in stat_keys:
        # Strictly before the cutoff, like the box scores above.
        _conference_strengths(config, season, cutoff, totals, team_ids)
    if ADJUSTED_KEYS & set(stat_keys):
        # Also strictly before the cutoff: the solve only sees earlier games.
        _adjusted_stats(config, season, cutoff, stat_keys, totals, team_ids)
    return dict(totals), games.values("game_id").distinct().count()


def _kickoffs(games: QuerySet[TeamGameStat]) -> dict[int, list[GameRef]]:
    """Return ``{team id: [(kickoff, game id)]}`` for the games with a kickoff time.

    A game with no kickoff cannot be placed in order, so a last-N window
    leaves it out.
    """
    rows = (
        games.filter(game__start_date__isnull=False)
        .values_list("team_season__team_id", "game__start_date", "game_id")
        .distinct()
    )
    found: defaultdict[int, list[GameRef]] = defaultdict(list)
    for team_id, kickoff, game_id in rows:
        found[team_id].append((kickoff, game_id))
    return found


def _window_totals(
    config: RankingConfig,
    season: int,
    stored: set[str],
    cutoff: datetime | None,
    last_n: int,
    reach_back: bool,
    reference: datetime | None = None,
) -> tuple[dict[int, dict[str, float]], int]:
    """Return each team's box scores summed over its last-N window, and the games used.

    The window is picked from games that kicked off before the cutoff (and, with
    reach-back, the previous season's, which are older still), so a game at or
    after the cutoff never changes it. Last season's games are read for the
    teams in this season's cohort, whatever division they were in last year.

    With a recency ``reference`` each picked game is weighed by its age, reach-back
    games included, so a game from last season counts for little unless the
    half-life is long (docs/recency-weighting.md).
    """
    current = _kickoffs(_team_games(config, season, cutoff))
    prior: dict[int, list[GameRef]] = {}
    if reach_back:
        prior = _kickoffs(
            _team_games(config, season - 1, cutoff, cohort_team_ids(config, season))
        )
    window = select_window(current, prior, last_n, reach_back)
    picked = {(team_id, game_id) for team_id, ids in window.items() for game_id in ids}
    half_life = config.recency_half_life_weeks
    weights: dict[int, float] = {}
    if reference is not None and half_life is not None:
        kickoffs = {
            gid: when
            for refs in (*current.values(), *prior.values())
            for when, gid in refs
        }
        weights = {
            gid: recency_factor(reference, kickoffs[gid], half_life)
            for _team, gid in picked
        }
    totals: defaultdict[int, dict[str, float]] = defaultdict(dict)
    rows = TeamGameStat.objects.filter(
        team_season__team_id__in=window.keys(),
        game_id__in={game_id for _team, game_id in picked},
        stat_definition__key__in=stored - {GAMES_KEY},
    ).values_list("team_season__team_id", "game_id", "stat_definition__key", "value")
    for team_id, game_id, key, value in rows:
        if (team_id, game_id) in picked:
            weight = weights.get(game_id, 1.0)
            totals[team_id][key] = totals[team_id].get(key, 0.0) + value * weight
    for team_id, ids in window.items():
        if team_id in totals:
            totals[team_id][GAMES_KEY] = sum(weights.get(g, 1.0) for g in ids)
    return dict(totals), len({game_id for _team, game_id in picked})


def build_as_of_matrix(
    config: RankingConfig,
    season: int,
    stat_keys: list[str],
    cutoff: datetime | None,
) -> tuple[dict[int, dict[str, float | None]], int]:
    """Return ``({team id: {stat key: value}}, games counted)`` as of ``cutoff``.

    Only games with ``start_date`` strictly before ``cutoff`` are read, so
    nothing that happened at or after it can reach the result. A ``cutoff`` of
    None reads every game played so far (season to date, for a ranking with a
    game filter). Every key in ``stat_keys`` must be available (see
    ``split_availability``, with ``filtered`` when the config has a game filter).

    The game filters (``docs/game-filters.md``) narrow which games are summed:
    FBS-only drops games against other opponents, and last N keeps each team's
    newest N games. Last N and the prior-season blend never combine.

    A config that blends in the previous season also reads that season's box
    scores in full. They all kicked off before this season began, so they sit
    before any cutoff of this season. The prior weight of a fading blend uses
    each team's games before the cutoff (``docs/prior-season-blend.md``).
    """
    stored: set[str] = set()
    for key in stat_keys:
        stored |= stored_inputs(key)
    window = GameFilter.from_config(config)
    reference = recency_reference(config, season, cutoff)
    if window.last_n is not None:
        totals, games_counted = _window_totals(
            config, season, stored, cutoff, window.last_n, window.reach_back, reference
        )
        return _matrix(totals, stat_keys), games_counted
    totals, games_counted = _box_totals(
        config, season, stored, stat_keys, cutoff, reference=reference
    )
    setting = PriorSetting.from_config(config)
    if setting.enabled:
        team_ids = cohort_team_ids(config, season)
        prior, _prior_games = _box_totals(
            config, season - 1, stored, stat_keys, None, team_ids
        )
        # A fading prior weight follows real games played, not recency-weighted ones.
        played = (
            raw_games_played(_team_games(config, season, cutoff))
            if reference is not None
            else {t: v[GAMES_KEY] for t, v in totals.items() if GAMES_KEY in v}
        )
        totals = blend_inputs(totals, prior, setting, played, stored | set(stat_keys))
    return _matrix(totals, stat_keys), games_counted


def _matrix(
    totals: dict[int, dict[str, float]], stat_keys: list[str]
) -> dict[int, dict[str, float | None]]:
    """Work out derived stats from each team's summed inputs; keep ``stat_keys``."""
    wanted = set(stat_keys)
    matrix: dict[int, dict[str, float | None]] = {}
    for team_id, values in totals.items():
        rated = with_game_rates(values)
        combined: Mapping[str, float] = {**rated, **derive_team_stats(rated)}
        matrix[team_id] = {key: combined.get(key) for key in wanted}
    return matrix


def as_of_cache_key(
    config_hash: str,
    season: int,
    cutoff: datetime | None,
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
        f":{cutoff.isoformat() if cutoff is not None else 'to-date'}:{run}"
    )
    return key if prior_run_id is None else f"{key}:prior{prior_run_id}"


def _formula_as_of(
    config: RankingConfig, season: int, cutoff: datetime | None
) -> tuple[list[str], list[str], ScoringResult | None, int]:
    """Score a formula ranking as of ``cutoff``.

    Returns ``(available, unavailable, result, games counted)``. A formula needs
    every stat it reads: dropping one would change what it means, so when any
    stat has no game-level source nothing is scored and all the unavailable
    stats are listed.
    """
    formula = parse_formula(config.formula)
    available, unavailable = split_availability(
        list(formula.variables), filtered=config.has_game_filter
    )
    if unavailable:
        return available, unavailable, None, 0
    matrix, games_counted = build_as_of_matrix(
        config, season, list(formula.variables), cutoff
    )
    result = score_formula(matrix, formula, MissingPolicy(config.missing_policy))
    return available, unavailable, result, games_counted


def _staged_as_of(
    config: RankingConfig,
    season: int,
    cutoff: datetime | None,
    specs: list[StageSpec] | None = None,
) -> tuple[list[str], list[str], ScoringResult | None, int]:
    """Score a multi-step ranking as of ``cutoff``.

    Like a formula, a graph needs every stat it reads: dropping one would change
    what its stage means. If any stat has no game-level source nothing is scored
    and all the unavailable stats are listed.
    """
    specs = config_specs(config) if specs is None else specs
    keys = all_stat_keys(specs)
    available, unavailable = split_availability(keys, filtered=config.has_game_filter)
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
    cutoff: datetime | None,
    *,
    use_cache: bool = True,
    season: int | None = None,
    versions: tuple[int | None, int | None] | None = None,
    components: list[ScoringComponent] | None = None,
    specs: list[StageSpec] | None = None,
) -> AsOfRanking:
    """Score ``config`` using only games that kicked off before ``cutoff``.

    A ``cutoff`` of None uses every game played so far, which is how a ranking
    with a game filter (FBS-only, last N) is scored season to date: those
    options need box scores, so they never read season stats.

    ``season`` overrides the config's own season, so a backtest (E9-06) can
    apply one recipe to earlier seasons.

    A caller that scores one config at many cutoffs passes what it has already
    read: ``versions`` (``compute.data_versions``), and the saved ``components``
    or stage ``specs``.

    Components with no game-level source are reported in ``unavailable`` and
    left out (a formula ranking is not scored at all if any stat it reads is
    unavailable). The cache key holds the config hash, season, cutoff and latest
    non-status sync run, so a new sync recomputes with no invalidation.
    """
    season = season if season is not None else resolve_season(config)
    run_id, prior_run_id = versions or data_versions(config, season)
    key = as_of_cache_key(config.config_hash, season, cutoff, run_id, prior_run_id)
    if use_cache:
        hit = cache.get(key)
        if isinstance(hit, AsOfRanking):
            logger.debug("As-of ranking cache hit for config %s", config.pk)
            return replace(hit, from_cache=True)
    result: ScoringResult | None = None
    games_counted = 0
    if config.is_algebraic or config.is_staged:
        available_keys, unavailable, result, games_counted = (
            _staged_as_of(config, season, cutoff, specs)
            if config.is_staged
            else _formula_as_of(config, season, cutoff)
        )
        usable: list[ScoringComponent] = []
    else:
        components = config_components(config) if components is None else components
        available_keys, unavailable = split_availability(
            [c.key for c in components], filtered=config.has_game_filter
        )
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
