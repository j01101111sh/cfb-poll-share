"""Rank teams by the points they earn in each game (game-points rankings).

A scheme is a list of rules, each worth some points (possibly negative). In
every completed game a team earns the points of each rule that applies to it,
and its score is the total, or the average per game played. The result is an
ordinary ``ScoringResult``, so ranking pages, polls comparison and exports work
unchanged: each rule is a "component" and a team's contribution is the points
that rule earned it.

Decisions (also in ``docs/game-points-rankings.md``):

- **Sum or average.** The ranking chooses; the default is the average per game,
  so a team that has played fewer games (a bye, or a game not yet played) is not
  behind. Only games a team played count: a bye week adds nothing and no game.
- **Which games.** Completed, not cancelled, both scores known. With a cutoff
  only games that kicked off **strictly before** it count (a game with no
  start date never does), which is what keeps a past week and a model's pick
  free of lookahead. Without a cutoff, every completed game counts.
- **Missing box scores.** A result rule (win, loss, margin) needs only the final
  score. A stat rule needs the team's value, and for "beat the opponent" the
  opponent's too; a game without them earns nothing from that rule.
- **Who is ranked.** Teams in the ranking's cohort. Opponents need not be.
- **Where it is computed.** Rows are read in two queries and added up in plain
  Python: rules compare two teams' values in one game, which does not fit the
  one-row-per-stat shape of the warehouse well, and a season is a few thousand
  rows. Page requests never call CFBD.

Deferred: opponent-strength and home/away multipliers.
"""

import logging
import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from django.core.cache import cache
from django.db.models import Q

from rankings.models import RankingConfig
from rankings.models.points_rule import Comparison, RuleKind
from rankings.models.ranking_config import Aggregation
from rankings.services.compute import (
    CACHE_TIMEOUT_SECONDS,
    cohort_filter,
    latest_sync_run_id,
    resolve_season,
)
from rankings.services.scoring import ScoringResult, TeamScore, rank_composites
from stats.models import Game, TeamGameStat, TeamSeason

logger = logging.getLogger(__name__)

CACHE_KEY_VERSION = 1
# A team whose scores have no spread has nothing to standardize.
_NO_SPREAD = 1e-12


@dataclass(frozen=True, slots=True)
class RuleSpec:
    """A rule as the engine reads it: plain data, no database."""

    kind: str
    points: float
    stat_key: str = ""
    stat_label: str = ""
    comparison: str = ""
    threshold: float | None = None
    margin_min: float | None = None
    margin_max: float | None = None

    @property
    def description(self) -> str:
        """Return the rule in words, such as ``Total Yards at least 400``."""
        stat = self.stat_label or self.stat_key
        match self.kind:
            case RuleKind.WIN:
                return "Win the game"
            case RuleKind.LOSS:
                return "Lose the game"
            case RuleKind.STAT_THRESHOLD:
                word = (
                    "at least" if self.comparison == Comparison.AT_LEAST else "at most"
                )
                return f"{stat} {word} {self.threshold:g}"
            case RuleKind.STAT_VS_OPPONENT:
                word = "More" if self.comparison == Comparison.MORE else "Fewer"
                return f"{word} {stat} than the opponent"
            case _:
                return f"Margin {_band_text(self.margin_min, self.margin_max)}"


def _band_text(low: float | None, high: float | None) -> str:
    """Return a margin range in words: ``7 to 13``, ``14 or more``, ``under 0``."""
    if low is not None and high is not None:
        return f"{low:g} to under {high:g}"
    if low is not None:
        return f"{low:g} or more"
    return f"under {high:g}"


@dataclass(frozen=True, slots=True)
class TeamGame:
    """One team's side of one game: the score and the box-score values it has.

    ``stats`` holds the team's own values and ``opponent_stats`` the other
    side's, by stat key. A key is absent when the box score has no value.
    """

    team_id: int
    points_for: int
    points_against: int
    stats: Mapping[str, float]
    opponent_stats: Mapping[str, float]


def rule_applies(rule: RuleSpec, game: TeamGame) -> bool:
    """Return whether ``rule`` earns its points for this team in this game."""
    margin = game.points_for - game.points_against
    match rule.kind:
        case RuleKind.WIN:
            return margin > 0
        case RuleKind.LOSS:
            return margin < 0
        case RuleKind.MARGIN_BAND:
            return (rule.margin_min is None or margin >= rule.margin_min) and (
                rule.margin_max is None or margin < rule.margin_max
            )
        case RuleKind.STAT_THRESHOLD:
            value = game.stats.get(rule.stat_key)
            if value is None or rule.threshold is None:
                return False
            if rule.comparison == Comparison.AT_LEAST:
                return value >= rule.threshold
            return value <= rule.threshold
        case RuleKind.STAT_VS_OPPONENT:
            mine = game.stats.get(rule.stat_key)
            theirs = game.opponent_stats.get(rule.stat_key)
            if mine is None or theirs is None:
                return False
            return (
                mine > theirs if rule.comparison == Comparison.MORE else mine < theirs
            )
        case _:
            return False


def rule_key(index: int) -> str:
    """Return the key a rule's column uses in a result (``r1``, ``r2``, ...)."""
    return f"r{index + 1}"


def score_game_points(
    games: Iterable[TeamGame],
    rules: Sequence[RuleSpec],
    aggregation: str = Aggregation.PER_GAME,
) -> ScoringResult:
    """Score teams from their games under ``rules``; pure, no database.

    A team's contribution for a rule is the points the rule earned it, summed
    (or averaged per game); its composite is their sum. Weights are each rule's
    share of the absolute points handed out, and are only used for labels.
    Teams that played no game are absent. Ties share a rank.
    """
    earned: dict[int, list[float]] = defaultdict(lambda: [0.0] * len(rules))
    played: defaultdict[int, int] = defaultdict(int)
    for game in games:
        played[game.team_id] += 1
        row = earned[game.team_id]
        for index, rule in enumerate(rules):
            if rule_applies(rule, game):
                row[index] += rule.points
    divisor = {
        team: (n if aggregation == Aggregation.PER_GAME else 1)
        for team, n in played.items()
    }
    contributions = {
        team: {rule_key(i): value / divisor[team] for i, value in enumerate(row)}
        for team, row in earned.items()
    }
    composites = {team: sum(parts.values()) for team, parts in contributions.items()}
    ranks = rank_composites(composites)
    scores = tuple(
        sorted(
            (
                TeamScore(
                    team_id=team,
                    composite=composites[team],
                    rank=ranks[team],
                    contributions=contributions[team],
                )
                for team in composites
            ),
            key=lambda score: (score.rank, score.team_id),
        )
    )
    magnitude = [
        sum(abs(parts[rule_key(i)]) for parts in contributions.values())
        for i in range(len(rules))
    ]
    total = sum(magnitude)
    weights = {
        rule_key(i): (m / total if total else 1 / len(rules))
        for i, m in enumerate(magnitude)
    }
    return ScoringResult(scores=scores, weights=weights)


def standardize(result: ScoringResult) -> ScoringResult:
    """Return ``result`` with composites as z-scores, for turning into a margin.

    The margin model (ADR 0006) expects z-score composites, but a game-points
    composite is in points per game. Contributions are scaled the same way and
    keep summing to the composite. A cohort with no spread gets all zeros.
    """
    values = [score.composite for score in result.scores]
    if len(values) < 2:
        return replace(
            result,
            scores=tuple(
                replace(
                    s, composite=0.0, contributions=dict.fromkeys(s.contributions, 0.0)
                )
                for s in result.scores
            ),
        )
    mean = statistics.fmean(values)
    spread = statistics.pstdev(values)
    scale = 1 / spread if spread > _NO_SPREAD else 0.0
    n_rules = len(result.weights)
    return replace(
        result,
        scores=tuple(
            replace(
                s,
                composite=(s.composite - mean) * scale,
                # The mean is shared out evenly, so the parts still sum to the z-score.
                contributions={
                    k: (v - mean / n_rules) * scale for k, v in s.contributions.items()
                },
            )
            for s in result.scores
        ),
    )


def load_team_games(
    config: RankingConfig,
    season: int,
    stat_keys: Iterable[str],
    cutoff: datetime | None = None,
) -> tuple[list[TeamGame], int]:
    """Return one ``TeamGame`` per cohort team per game, and the games read.

    ``cutoff`` limits the games to those that kicked off strictly before it, and
    ``None`` means every completed game. Only ``config``'s cohort is read.
    """
    cohort = TeamSeason.objects.filter(cohort_filter(config, ""), season_id=season)
    games = Game.objects.filter(
        Q(home_team_season__in=cohort) | Q(away_team_season__in=cohort),
        season_id=season,
        completed=True,
        cancelled=False,
        home_points__isnull=False,
        away_points__isnull=False,
    )
    if cutoff is not None:
        games = games.filter(start_date__lt=cutoff)
    keys = set(stat_keys)
    values: defaultdict[tuple[int, int], dict[str, float]] = defaultdict(dict)
    if keys:
        rows = TeamGameStat.objects.filter(
            game__in=games, stat_definition__key__in=keys
        ).values_list("game_id", "team_season_id", "stat_definition__key", "value")
        for game_id, team_season_id, key, value in rows.iterator():
            values[(game_id, team_season_id)][key] = value
    cohort_ids = set(cohort.values_list("pk", flat=True))
    rows_out: list[TeamGame] = []
    games_seen: set[int] = set()
    fields = games.values_list(
        "pk",
        "home_team_season_id",
        "away_team_season_id",
        "home_team_season__team_id",
        "away_team_season__team_id",
        "home_points",
        "away_points",
    )
    for game_id, home_ts, away_ts, home_team, away_team, home_pts, away_pts in fields:
        games_seen.add(game_id)
        home_stats = values.get((game_id, home_ts), {})
        away_stats = values.get((game_id, away_ts), {})
        if home_ts in cohort_ids:
            rows_out.append(
                TeamGame(home_team, home_pts, away_pts, home_stats, away_stats)
            )
        if away_ts in cohort_ids:
            rows_out.append(
                TeamGame(away_team, away_pts, home_pts, away_stats, home_stats)
            )
    return rows_out, len(games_seen)


def config_rules(config: RankingConfig) -> list[RuleSpec]:
    """Return the saved rules of ``config`` in the shape the engine reads."""
    return [
        RuleSpec(
            kind=row.kind,
            points=float(row.points),
            stat_key=row.stat.key if row.stat else "",
            stat_label=row.stat.label if row.stat else "",
            comparison=row.comparison,
            threshold=row.threshold,
            margin_min=row.margin_min,
            margin_max=row.margin_max,
        )
        for row in config.points_rules.select_related("stat")
    ]


def score_rules(
    config: RankingConfig,
    season: int,
    rules: Sequence[RuleSpec],
    cutoff: datetime | None = None,
) -> tuple[ScoringResult, int]:
    """Score ``config``'s cohort under ``rules``; return the result and games counted.

    ``config`` may be unsaved (the builder previews this way). No caching.
    """
    games, counted = load_team_games(
        config, season, {r.stat_key for r in rules if r.stat_key}, cutoff
    )
    return score_game_points(games, rules, config.aggregation), counted


def cache_key(
    config_hash: str, season: int, cutoff: datetime | None, run: int | None
) -> str:
    """Return the cache key for one recipe, cutoff and data version."""
    when = cutoff.isoformat() if cutoff is not None else "season"
    return (
        f"ranking-points:v{CACHE_KEY_VERSION}:{config_hash}:{season}:{when}:{run or 0}"
    )


@dataclass(frozen=True, slots=True)
class PointsRanking:
    """A scored game-points ranking and how many games fed it."""

    season: int
    result: ScoringResult
    rules: tuple[RuleSpec, ...]
    games_counted: int


def compute_points_ranking(
    config: RankingConfig, cutoff: datetime | None = None, *, use_cache: bool = True
) -> PointsRanking:
    """Score a saved game-points ranking, from cache while its data is unchanged.

    The key holds the config hash, season, cutoff and latest non-status sync run,
    so a new sync or an edited scheme recomputes with nothing to invalidate.
    """
    season = resolve_season(config)
    rules = tuple(config_rules(config))
    key = cache_key(config.config_hash, season, cutoff, latest_sync_run_id(season))
    if use_cache:
        hit = cache.get(key)
        if isinstance(hit, PointsRanking):
            logger.debug("Game-points cache hit for config %s", config.pk)
            return hit
    result, counted = score_rules(config, season, rules, cutoff)
    computed = PointsRanking(season, result, rules, counted)
    if use_cache:
        cache.set(key, computed, CACHE_TIMEOUT_SECONDS)
    return computed
