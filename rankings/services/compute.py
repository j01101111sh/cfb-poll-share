"""Compute a saved ranking from the warehouse, cached until the data changes.

``compute_ranking`` loads one team-by-stat matrix, scores it with the engine
(``rankings.services.scoring``) and keeps the result in the Django cache. The
cache key is built from three things, so nothing needs to be deleted by hand:

- ``RankingConfig.config_hash``: any change to the recipe gives a new key.
- The resolved season: a config with no season follows the current season.
- The id of the latest sync run for that season: a new sync gives a new key.

Old entries are never read again and simply expire. Page requests use only the
database for the key lookup (one small query) and never call CFBD.
"""

import logging
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from django.core.cache import cache
from django.db.models import Max, Q

from rankings.models.ranking_config import (
    Cohort,
    MissingPolicy,
    Normalization,
    PriorMode,
    RankingConfig,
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
from rankings.services.stages import StageSpec, all_stat_keys, score_stages
from rankings.services.stat_checks import StatInfo
from stats.models import Classification, SyncRun, TeamSeason, TeamSeasonStat
from stats.services.conference_strength import (
    CONFERENCE_STRENGTH_KEY,
    team_conference_strength,
)
from stats.services.derived_team_stats import EXPRESSIONS, derive_team_stats, input_keys
from stats.services.game_totals import (
    GAME_KEYS,
    GAMES_KEY,
    OPP_WIN_PCT_KEY,
    game_totals,
)
from stats.services.opponent_adjusted import ADJUSTED_KEYS, adjusted_team_stats
from stats.services.season import current_season
from stats.services.strength_of_record import SOR_KEY, strength_of_record

logger = logging.getLogger(__name__)

CACHE_KEY_VERSION = 1
# Entries are keyed by data version, so this only bounds how long dead keys linger.
CACHE_TIMEOUT_SECONDS = 7 * 24 * 60 * 60


@dataclass(frozen=True, slots=True)
class ComputedRanking:
    """A scored ranking and the data version it was computed from.

    ``sync_run_id`` is the latest sync run for the season when it was
    computed (None before any run). ``from_cache`` is False on the call that
    did the work.
    """

    config_hash: str
    season: int
    sync_run_id: int | None
    result: ScoringResult
    from_cache: bool = False


def resolve_season(config: RankingConfig) -> int:
    """Return the config's season, or the current season when it has none."""
    season_id = cast("int | None", config.season_id)
    return season_id if season_id is not None else current_season()


def latest_sync_run_id(season: int) -> int | None:
    """Return the newest sync run id for ``season``, or None if it has none.

    Game status polling (``Kind.STATUS``) is left out: it only moves kickoff
    and score fields and never changes the team season stats a ranking reads,
    so counting it would drop the cache every few minutes on game days.
    """
    latest = (
        SyncRun.objects.filter(season=season)
        .exclude(kind=SyncRun.Kind.STATUS)
        .aggregate(latest=Max("id"))["latest"]
    )
    return cast("int | None", latest)


def cache_key(
    config_hash: str,
    season: int,
    sync_run_id: int | None,
    prior_run_id: int | None = None,
) -> str:
    """Return the cache key for one recipe, season and data version.

    ``prior_run_id`` is the latest sync run of the previous season, given only
    by a ranking that blends it in (see ``prior_data_version``), so a sync of
    last season's data also gives a new key.
    """
    run = sync_run_id if sync_run_id is not None else 0
    key = f"ranking:v{CACHE_KEY_VERSION}:{config_hash}:{season}:{run}"
    return key if prior_run_id is None else f"{key}:prior{prior_run_id}"


def prior_data_version(config: RankingConfig, season: int) -> int | None:
    """Return the previous season's latest sync run id (0 if none), or None.

    None when the ranking does not blend the previous season in, which keeps
    the key of every other ranking unchanged.
    """
    if not config.has_prior:
        return None
    return latest_sync_run_id(season - 1) or 0


def data_versions(config: RankingConfig, season: int) -> tuple[int | None, int | None]:
    """Return the sync run ids a cache key holds: the season's and the prior one's.

    A caller that scores one config many times reads them once and passes them on.
    """
    return latest_sync_run_id(season), prior_data_version(config, season)


def cohort_filter(config: RankingConfig, prefix: str = "team_season__") -> Q:
    """Return the filter that selects the config's cohort.

    ``prefix`` is the path to the ``TeamSeason`` (empty on ``TeamSeason`` itself).
    """
    if config.cohort == Cohort.CONFERENCE:
        return Q(**{f"{prefix}conference_id": config.conference_id})
    classes = [Classification.FBS]
    if config.cohort == Cohort.FBS_FCS:
        classes.append(Classification.FCS)
    return Q(**{f"{prefix}classification__in": classes})


def team_scope(config: RankingConfig, prefix: str, team_ids: set[int] | None) -> Q:
    """Return the filter for the teams to read: the cohort, or exactly ``team_ids``.

    ``prefix`` is the path to the ``TeamSeason`` (empty on ``TeamSeason`` itself).
    """
    if team_ids is None:
        return cohort_filter(config, prefix)
    return Q(**{f"{prefix}team_id__in": team_ids})


def stored_values(
    config: RankingConfig,
    season: int,
    stat_keys: list[str],
    team_ids: set[int] | None = None,
) -> dict[int, dict[str, float]]:
    """Return ``{team id: {stored input key: value}}`` for one season.

    One query reads every stored stat the keys need, including the inputs of
    derived stats. The cohort is the config's, unless ``team_ids`` names the
    teams to read (the prior season of a blended ranking is read for the teams
    in this season's cohort, whatever their classification was last year).
    """
    stored_keys: set[str] = set()
    for key in stat_keys:
        expression = EXPRESSIONS.get(key)
        stored_keys |= input_keys(expression) if expression else {key}
    rows = (
        TeamSeasonStat.objects.filter(
            team_scope(config, "team_season__", team_ids),
            team_season__season_id=season,
            stat_definition__key__in=stored_keys,
        )
        .values_list("team_season__team_id", "stat_definition__key", "value")
        .iterator()
    )
    stored: defaultdict[int, dict[str, float]] = defaultdict(dict)
    for team_id, key, value in rows:
        stored[team_id][key] = value
    if stored_keys & GAME_KEYS:
        # Points and games come from game results, not stored stats, so a team
        # with games but no stored stats is still in the cohort.
        totals = game_totals(
            season_id=season, include_opponents=OPP_WIN_PCT_KEY in stored_keys
        )
        cohort = TeamSeason.objects.filter(
            team_scope(config, "", team_ids), season_id=season, pk__in=totals.keys()
        ).values_list("team_id", "pk")
        for team_id, team_season_id in cohort:
            stored[team_id].update(totals[team_season_id])
    if SOR_KEY in stat_keys:
        # Worked out per season from every team's rating, then matched to teams.
        records = strength_of_record(season)
        cohort = TeamSeason.objects.filter(
            team_scope(config, "", team_ids), season_id=season, pk__in=records.keys()
        ).values_list("team_id", "pk")
        for team_id, team_season_id in cohort:
            stored[team_id][SOR_KEY] = records[team_season_id]
    if CONFERENCE_STRENGTH_KEY in stat_keys:
        strengths = team_conference_strength(season)
        cohort = TeamSeason.objects.filter(
            team_scope(config, "", team_ids),
            season_id=season,
            pk__in=strengths.keys(),
        ).values_list("team_id", "pk")
        for team_id, team_season_id in cohort:
            stored[team_id][CONFERENCE_STRENGTH_KEY] = strengths[team_season_id]
    wanted_adjusted = ADJUSTED_KEYS & set(stat_keys)
    if wanted_adjusted:
        # Solved per season from every game, then matched to the cohort.
        adjusted = adjusted_team_stats(
            season, sorted(wanted_adjusted), options=config.adjust_options
        )
        cohort = TeamSeason.objects.filter(
            team_scope(config, "", team_ids), season_id=season, pk__in=adjusted.keys()
        ).values_list("team_id", "pk")
        for team_id, team_season_id in cohort:
            stored[team_id].update(adjusted[team_season_id])
    return dict(stored)


def cohort_team_ids(config: RankingConfig, season: int) -> set[int]:
    """Return the ids of the teams in the config's cohort in ``season``."""
    return set(
        TeamSeason.objects.filter(
            cohort_filter(config, ""), season_id=season
        ).values_list("team_id", flat=True)
    )


def games_played(season: int, team_ids: set[int]) -> dict[int, float]:
    """Return ``{team id: games counted so far}`` for ``season``."""
    totals = game_totals(season_id=season)
    pairs = TeamSeason.objects.filter(
        season_id=season, pk__in=totals.keys(), team_id__in=team_ids
    ).values_list("team_id", "pk")
    return {team_id: totals[pk][GAMES_KEY] for team_id, pk in pairs}


def build_matrix(
    config: RankingConfig, season: int, stat_keys: list[str]
) -> dict[int, dict[str, float | None]]:
    """Return ``{team id: {stat key: value}}`` for the config's cohort.

    One query reads every stored stat the components need, including the
    inputs of derived stats, which are then computed in Python with the same
    expressions the leaderboards use. Teams with no values at all are absent.

    When the config blends in the previous season (``prior_blend``), the stored
    inputs of both seasons are mixed first, so derived stats come out of the
    blended totals. That costs the prior season's reads, one more cohort query,
    and, for a fading weight, the current season's game totals.
    """
    if config.needs_game_level:
        # Game filters and recency weighting are read from box scores
        # (docs/game-filters.md, docs/recency-weighting.md).
        # Imported here because ``as_of`` imports this module.
        from rankings.services.as_of import build_as_of_matrix  # circular import

        return build_as_of_matrix(config, season, stat_keys, None)[0]
    stored = stored_values(config, season, stat_keys)
    setting = PriorSetting.from_config(config)
    if setting.enabled:
        stored_keys: set[str] = set()
        for key in stat_keys:
            expression = EXPRESSIONS.get(key)
            stored_keys |= input_keys(expression) if expression else {key}
        team_ids = cohort_team_ids(config, season)
        prior = stored_values(config, season - 1, stat_keys, team_ids)
        games = (
            games_played(season, team_ids) if setting.mode == PriorMode.DECAYING else {}
        )
        stored = blend_inputs(
            stored, prior, setting, games, stored_keys | set(stat_keys)
        )
        if team_ids and not prior:
            logger.warning(
                "Ranking blends season %s into %s, but season %s has no stats",
                season - 1,
                season,
                season - 1,
            )
    wanted = set(stat_keys)
    matrix: dict[int, dict[str, float | None]] = {}
    for team_id, values in stored.items():
        combined: Mapping[str, float] = {**values, **derive_team_stats(values)}
        matrix[team_id] = {key: combined.get(key) for key in wanted}
    return matrix


def score_components(
    config: RankingConfig,
    season: int,
    components: Sequence[ScoringComponent],
    stat_info: Mapping[str, StatInfo] | None = None,
) -> ScoringResult:
    """Score the cohort and options of ``config`` with the given ``components``.

    ``config`` may be unsaved and need not have components of its own, which is
    how the builder previews a recipe before it is saved. No caching happens.
    """
    matrix = build_matrix(config, season, [c.key for c in components])
    options = ScoringOptions(
        normalization=Normalization(config.normalization),
        missing_policy=MissingPolicy(config.missing_policy),
    )
    return score_teams(matrix, components, options, stat_info)


def config_components(config: RankingConfig) -> list[ScoringComponent]:
    """Return the config's saved components in the shape the engine scores.

    An unsaved draft (``rankings.services.draft``) carries its own rows.
    """
    if config.draft_components is not None:
        return list(config.draft_components)
    return [
        ScoringComponent(
            key=row.stat.key,
            weight=row.weight,
            higher_is_better=row.stat.higher_is_better,
        )
        for row in config.components.select_related("stat")
    ]


def score_formula_config(config: RankingConfig, season: int) -> ScoringResult:
    """Score a formula ranking (``config.formula``) for ``season``, with no caching.

    The formula is evaluated in Python over the same team-by-stat matrix the
    weighted rankings use, so a formula costs the same queries as a weighted
    ranking with the same stats (docs/formula-rankings.md). ``config`` may be
    unsaved. Raises ``FormulaError`` if the formula does not parse.
    """
    formula = parse_formula(config.formula)
    matrix = build_matrix(config, season, list(formula.variables))
    return score_formula(matrix, formula, MissingPolicy(config.missing_policy))


def score_staged_config(config: RankingConfig, season: int) -> ScoringResult:
    """Score a multi-step ranking for ``season``, with no caching.

    Every stage reads the one team-by-stat matrix the cohort already needs, so a
    graph costs the same queries as a weighted ranking over the same stats
    (docs/multi-step-rankings.md). ``config`` may be unsaved only if its stages
    are saved; use ``score_stage_specs`` to preview an unsaved graph.
    """
    specs = config_specs(config)
    return score_stage_specs(config, season, specs)


def score_stage_specs(
    config: RankingConfig, season: int, specs: Sequence[StageSpec]
) -> ScoringResult:
    """Score ``specs`` with the cohort and options of ``config``.

    ``config`` may be unsaved, which is how the builder previews a graph.
    Raises ``ValueError`` if the graph is not valid.
    """
    matrix = build_matrix(config, season, all_stat_keys(specs))
    options = ScoringOptions(
        normalization=Normalization(config.normalization),
        missing_policy=MissingPolicy(config.missing_policy),
    )
    return score_stages(matrix, specs, options, config.stage_pass)


def score_config(config: RankingConfig, season: int) -> ScoringResult:
    """Score ``config`` against the warehouse for ``season``, with no caching."""
    if config.is_staged:
        return score_staged_config(config, season)
    if config.is_algebraic:
        return score_formula_config(config, season)
    return score_components(config, season, config_components(config))


def compute_ranking(
    config: RankingConfig, *, use_cache: bool = True
) -> ComputedRanking:
    """Return the scored ranking for ``config``, from cache when the data is unchanged.

    Raises ``InvalidScoringInputError`` if a weighted config has no components,
    or ``FormulaError`` if a formula does not parse.
    ``use_cache=False`` skips both the read and the write.
    """
    season = resolve_season(config)
    run_id = latest_sync_run_id(season)
    key = cache_key(
        config.config_hash, season, run_id, prior_data_version(config, season)
    )
    if use_cache:
        hit = cache.get(key)
        if isinstance(hit, ScoringResult):
            logger.debug("Ranking cache hit for config %s", config.pk)
            return ComputedRanking(config.config_hash, season, run_id, hit, True)
    result = score_config(config, season)
    if use_cache:
        cache.set(key, result, CACHE_TIMEOUT_SECONDS)
        logger.debug("Ranking cache filled for config %s", config.pk)
    return ComputedRanking(config.config_hash, season, run_id, result)
