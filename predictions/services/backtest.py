"""Historical calibration backtests (E9-06).

A backtest asks how a ranking recipe would have forecast a past season. It is
kept strictly apart from forward results:

- **No lookahead.** Each game's composites come from
  ``rankings.services.as_of``: box scores of games that kicked off before the
  first kickoff of the game's week, never season-final stats.
- **Walk forward.** ``k`` and ``sigma`` are fitted (ADR 0006) on seasons
  strictly before the one being tested.
- **Never saved.** A report is returned, not stored, and is labelled
  ``Backtest``. It cannot reach a pick, forward accuracy or the predictive
  leaderboard because it writes nothing.
- **No CFBD calls.** Only seasons already in the warehouse are used. Seasons
  that are missing are listed so the caller can price them with the backfill
  planner (``stats.services.backfill.build_plan``).

The raw win probability is reported as is. A recalibration (ADR 0006) is not
applied here.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from predictions.services.margin import (
    DEFAULT_HFA,
    FitSample,
    MarginParameters,
    fit_parameters,
    forecast,
)
from predictions.services.metrics import (
    GradedPick,
    MetricResult,
    brier_score,
    log_loss,
    margin_mae,
    straight_up_accuracy,
)
from rankings.models.ranking_config import Normalization, RankingConfig
from rankings.services.as_of import compute_ranking_as_of, cutoff_for_week
from rankings.services.scoring import InvalidScoringInputError
from stats.models import Game
from stats.models.game import SeasonType

logger = logging.getLogger(__name__)

# Shown beside every result so it is never mistaken for a forward record.
LABEL = "Backtest"

# Most earlier seasons used to fit k and sigma when none are named.
MAX_HISTORY_SEASONS = 5


@dataclass(frozen=True, slots=True)
class SeasonSamples:
    """Finished games of one season with as-of composites.

    ``skipped`` counts finished games left out because a team had no composite
    yet (for example week 1, before any box score exists) or the game was tied.
    ``unavailable`` lists recipe stats with no game-level source.
    """

    season: int
    samples: tuple[FitSample, ...]
    skipped: int
    unavailable: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BacktestReport:
    """The outcome of backtesting one season. Always labelled ``Backtest``."""

    season: int
    params: MarginParameters
    training_seasons: tuple[int, ...]
    training_games: int
    games: int
    skipped_games: int
    straight_up: MetricResult
    brier: MetricResult
    log_loss: MetricResult
    margin_mae: MetricResult
    unavailable: tuple[str, ...]
    label: str = LABEL


def loaded_seasons_before(season: int, limit: int = MAX_HISTORY_SEASONS) -> list[int]:
    """Return up to ``limit`` seasons before ``season`` that have finished games."""
    years = (
        Game.objects.filter(season_id__lt=season, completed=True)
        .order_by("-season_id")
        .values_list("season_id", flat=True)
        .distinct()
    )
    return sorted(years[:limit])


def latest_seasons(count: int) -> list[int]:
    """Return the newest ``count`` seasons with finished games, newest first."""
    years = (
        Game.objects.filter(completed=True)
        .order_by("-season_id")
        .values_list("season_id", flat=True)
        .distinct()
    )
    return list(years[:count])


def has_games(season: int) -> bool:
    """Return True if the warehouse holds finished games for ``season``."""
    return Game.objects.filter(season_id=season, completed=True).exists()


def collect_samples(
    config: RankingConfig, season: int, season_type: str = SeasonType.REGULAR
) -> SeasonSamples:
    """Rebuild every finished game of a season with composites as of its week.

    Weeks are ranked one at a time, each from games before that week's first
    kickoff. Only games between two ranked teams are kept.
    """
    weeks = (
        Game.objects.filter(season_id=season, season_type=season_type)
        .order_by("week")
        .values_list("week", flat=True)
        .distinct()
    )
    samples: list[FitSample] = []
    skipped = 0
    unavailable: tuple[str, ...] = ()
    for week in weeks:
        rows = list(
            Game.objects.filter(
                season_id=season,
                season_type=season_type,
                week=week,
                completed=True,
                cancelled=False,
                home_points__isnull=False,
                away_points__isnull=False,
            ).values_list(
                "home_team_season__team_id",
                "away_team_season__team_id",
                "home_points",
                "away_points",
                "neutral_site",
            )
        )
        if not rows:
            continue
        composites = _week_composites(config, season, season_type, week)
        if composites is None:
            skipped += len(rows)
            continue
        by_team, unavailable = composites
        for home_id, away_id, home_points, away_points, neutral in rows:
            if (
                home_id not in by_team
                or away_id not in by_team
                or home_points == away_points
            ):
                skipped += 1
                continue
            samples.append(
                FitSample(
                    season=season,
                    home_composite=by_team[home_id],
                    away_composite=by_team[away_id],
                    home_margin=float(home_points - away_points),
                    neutral_site=neutral,
                )
            )
    return SeasonSamples(season, tuple(samples), skipped, unavailable)


def _week_composites(
    config: RankingConfig, season: int, season_type: str, week: int
) -> tuple[dict[int, float], tuple[str, ...]] | None:
    """Return ``({team id: composite}, unavailable stats)`` as of a week, or None."""
    cutoff = cutoff_for_week(season, season_type, week)
    if cutoff is None:
        return None
    try:
        ranking = compute_ranking_as_of(config, cutoff, season=season)
    except InvalidScoringInputError:
        # No box scores before this week (week 1), so nothing can be ranked.
        logger.debug("No as-of ranking for season %s week %s", season, week)
        return None
    if ranking.result is None:
        return None
    by_team = {score.team_id: score.composite for score in ranking.result.scores}
    return by_team, ranking.unavailable


def fit_history(
    config: RankingConfig,
    target_season: int,
    history: Sequence[int],
    *,
    hfa: float = DEFAULT_HFA,
) -> tuple[MarginParameters, int]:
    """Fit ``k`` and ``sigma`` from ``history`` seasons before ``target_season``.

    Returns the parameters and the number of games behind them. Seasons at or
    after the target are ignored, here and again inside ``fit_parameters``.
    """
    samples: list[FitSample] = []
    for season in sorted(set(history)):
        if season < target_season:
            samples.extend(collect_samples(config, season).samples)
    params = fit_parameters(
        samples,
        target_season=target_season,
        normalization=Normalization(config.normalization),
        hfa=hfa,
    )
    return params, len(samples)


def run_backtest(
    config: RankingConfig,
    season: int,
    *,
    history: Sequence[int] | None = None,
    hfa: float = DEFAULT_HFA,
) -> BacktestReport:
    """Forecast every finished game of ``season`` and score the forecasts.

    ``history`` names the earlier seasons used for the fit; by default the
    latest ``MAX_HISTORY_SEASONS`` loaded seasons before ``season``. With too
    little history the documented defaults apply (``params.fitted`` is False).
    """
    seasons = (
        sorted(s for s in history if s < season)
        if history is not None
        else loaded_seasons_before(season)
    )
    params, training_games = fit_history(config, season, seasons, hfa=hfa)
    target = collect_samples(config, season)
    picks: list[GradedPick] = []
    for sample in target.samples:
        call = forecast(
            params,
            sample.home_composite,
            sample.away_composite,
            neutral_site=sample.neutral_site,
        )
        picks.append(
            GradedPick(
                pick_home=call.pick_home,
                actual_home_margin=sample.home_margin,
                home_win_probability=call.home_win_probability,
                predicted_margin=call.margin,
            )
        )
    logger.info(
        "Backtest of season %s: %d games, %d skipped, fitted=%s",
        season,
        len(picks),
        target.skipped,
        params.fitted,
    )
    return BacktestReport(
        season=season,
        params=params,
        training_seasons=tuple(seasons),
        training_games=training_games,
        games=len(picks),
        skipped_games=target.skipped,
        straight_up=straight_up_accuracy(picks),
        brier=brier_score(picks),
        log_loss=log_loss(picks),
        margin_mae=margin_mae(picks),
        unavailable=target.unavailable,
    )
