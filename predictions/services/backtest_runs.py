"""Start, track and cap web backtest runs (#500).

A web backtest is the same leak-free ``backtest.run_backtest`` the command line
uses, run as a background task for a ranking's owner. Its state and finished
report live in the cache for ``RESULT_TTL_SECONDS`` and are never written to the
database, so no migration is needed and nothing outlives a day. Nothing reaches
a pick, a graded score or the leaderboard.

Caps per user (a run rebuilds every week of several seasons):

- one run at a time (``ACTIVE_TTL_SECONDS`` frees the slot if a worker dies);
- ``MAX_RUNS_PER_HOUR`` starts an hour.
"""

import logging
import secrets
from dataclasses import dataclass, replace
from enum import StrEnum

from django.core.cache import cache

from predictions.services import backtest
from predictions.services.backtest import BacktestReport
from rankings.models import RankingConfig
from rankings.services.access import Actor, require_edit
from rankings.services.draft import DraftError, DraftRecipe, build_draft
from rankings.services.scoring import InvalidScoringInputError

logger = logging.getLogger(__name__)

RESULT_TTL_SECONDS = 24 * 3600
ACTIVE_TTL_SECONDS = 15 * 60
MAX_RUNS_PER_HOUR = 10
# Try-before-save runs test the newest season only, or the newest three.
QUICK_SEASONS = 1
LONG_SEASONS = 3
_HOUR = 3600


class BacktestRunError(Exception):
    """A backtest could not be started or finished; the message is for the user."""


class RunStatus(StrEnum):
    """Where a run is."""

    QUEUED = "queued"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class BacktestRun:
    """The cached state of a run. ``report`` is set once ``status`` is done."""

    run_id: str
    owner_id: int
    ranking_slug: str
    season: int
    status: RunStatus
    report: BacktestReport | None = None
    error: str = ""
    # Try-before-save runs (#598): the unsaved recipe, how many seasons to
    # test, and one report per season. ``ranking_slug`` is empty for these.
    draft: DraftRecipe | None = None
    seasons: int = 1
    reports: tuple[BacktestReport, ...] = ()


def _run_key(run_id: str) -> str:
    """Return the cache key for a run."""
    return f"backtest:run:{run_id}"


def _active_key(user_id: int) -> str:
    """Return the cache key marking a user's running backtest."""
    return f"backtest:active:{user_id}"


def _rate_key(user_id: int) -> str:
    """Return the cache key counting a user's starts this hour."""
    return f"backtest:rate:{user_id}"


def get_run(run_id: str) -> BacktestRun | None:
    """Return a run, or None if it never existed or has expired."""
    run = cache.get(_run_key(run_id))
    return run if isinstance(run, BacktestRun) else None


def _store(run: BacktestRun) -> None:
    """Save ``run`` for display."""
    cache.set(_run_key(run.run_id), run, RESULT_TTL_SECONDS)


def reserve_slot(user_id: int) -> str | None:
    """Claim the user's one run slot and an hourly start; return why not, or None."""
    if not cache.add(_active_key(user_id), True, ACTIVE_TTL_SECONDS):
        return "One of your backtests is still running. Wait for it to finish."
    # Only starts that got a slot count against the hourly cap.
    cache.add(_rate_key(user_id), 0, _HOUR)
    if cache.incr(_rate_key(user_id)) > MAX_RUNS_PER_HOUR:
        cache.delete(_active_key(user_id))
        return f"You can start {MAX_RUNS_PER_HOUR} backtests an hour. Try again later."
    return None


def start_backtest(user: Actor, config: RankingConfig, season: int) -> BacktestRun:
    """Queue a run for the ranking's owner. Raises ``BacktestRunError`` on a cap."""
    require_edit(user, config)
    if config.is_manual:
        raise BacktestRunError(
            "A hand-ordered ranking has no formula, so it cannot be backtested."
        )
    if not backtest.has_games(season):
        raise BacktestRunError(
            f"Season {season} has no finished games in the database."
        )
    user_id = getattr(user, "pk", 0)
    if (why := reserve_slot(user_id)) is not None:
        raise BacktestRunError(why)
    run = BacktestRun(
        run_id=secrets.token_urlsafe(12),
        owner_id=user_id,
        ranking_slug=config.slug,
        season=season,
        status=RunStatus.QUEUED,
    )
    _store(run)
    # Imported here: the task module imports this one.
    from predictions.tasks.run_backtest import run_backtest  # circular import

    run_backtest.enqueue(run_id=run.run_id)
    return run


def start_draft_backtest(
    user_id: int, recipe: DraftRecipe, seasons: int = QUICK_SEASONS
) -> BacktestRun:
    """Queue a backtest of an unsaved recipe for a signed-in member (#598).

    ``seasons`` is 1 (the quick default) or ``LONG_SEASONS``. The recipe is
    checked first, so a bad one never takes the member's run slot. Raises
    ``BacktestRunError`` on a bad recipe, no data or a cap.
    """
    try:
        config = build_draft(recipe)
    except DraftError as error:
        raise BacktestRunError(str(error)) from error
    targets = draft_seasons(seasons)
    if not targets:
        raise BacktestRunError("No season has finished games in the database yet.")
    if (why := reserve_slot(user_id)) is not None:
        raise BacktestRunError(why)
    run = BacktestRun(
        run_id=secrets.token_urlsafe(12),
        owner_id=user_id,
        ranking_slug="",
        season=targets[0],
        status=RunStatus.QUEUED,
        draft=recipe,
        seasons=len(targets),
    )
    _store(run)
    logger.info("Queued draft backtest %s for %s", run.run_id, config.config_hash)
    # Imported here: the task module imports this one.
    from predictions.tasks.run_backtest import run_backtest  # circular import

    run_backtest.enqueue(run_id=run.run_id)
    return run


def draft_seasons(count: int) -> list[int]:
    """Return the newest ``count`` seasons with finished games, newest first."""
    return backtest.latest_seasons(count)


def _run_draft(run: BacktestRun, recipe: DraftRecipe) -> tuple[BacktestReport, ...]:
    """Backtest the draft on each target season, newest first.

    Every season is fitted on the one or two seasons before it only, and each
    week is ranked from games before that week (``backtest.run_backtest``).
    """
    config = build_draft(recipe)
    limit = 1 if run.seasons == QUICK_SEASONS else 2
    reports: list[BacktestReport] = []
    for season in draft_seasons(run.seasons):
        history = backtest.loaded_seasons_before(season, limit)
        reports.append(backtest.run_backtest(config, season, history=history))
    return tuple(reports)


def execute_run(run_id: str) -> None:
    """Run a queued backtest and store the outcome. Always frees the slot."""
    run = get_run(run_id)
    if run is None or run.status is not RunStatus.QUEUED:
        return
    try:
        if run.draft is not None:
            reports = _run_draft(run, run.draft)
            done = replace(run, status=RunStatus.DONE, reports=reports)
        else:
            config = RankingConfig.objects.get(slug=run.ranking_slug)
            report = backtest.run_backtest(config, run.season)
            done = replace(run, status=RunStatus.DONE, report=report)
    except (
        RankingConfig.DoesNotExist,
        InvalidScoringInputError,
        DraftError,
    ) as error:
        logger.info("Backtest %s failed: %s", run_id, error)
        done = replace(
            run,
            status=RunStatus.FAILED,
            error="This ranking could not be backtested.",
        )
    except Exception:
        logger.exception("Backtest %s crashed", run_id)
        done = replace(
            run, status=RunStatus.FAILED, error="The backtest failed unexpectedly."
        )
    finally:
        cache.delete(_active_key(run.owner_id))
    _store(done)
