"""Start, track and cap simulation runs (#521).

A run is a background task. Its state and finished report live in the cache for
``RESULT_TTL_SECONDS`` and are never written to the database, so no migration is
needed and nothing outlives a day. Only the model's owner may start or open a
run (``require_model_edit``), the same rule as classifying or editing.

Caps per user (a run is heavy: it fits parameters on earlier seasons):

- one run at a time (``ACTIVE_TTL_SECONDS`` frees the slot if a worker dies);
- ``MAX_RUNS_PER_HOUR`` starts an hour.
"""

import logging
import secrets
from dataclasses import dataclass, replace
from enum import StrEnum

from django.core.cache import cache

from predictions.models import PredictiveModel
from predictions.services.access import require_model_edit
from predictions.services.simulation_estimates import (
    SimulationError,
    estimate_from_week,
)
from predictions.services.simulation_grading import SimulationReport, grade_simulation
from rankings.services.access import Actor

logger = logging.getLogger(__name__)

RESULT_TTL_SECONDS = 24 * 3600
ACTIVE_TTL_SECONDS = 15 * 60
MAX_RUNS_PER_HOUR = 10
_HOUR = 3600


class RunStatus(StrEnum):
    """Where a run is."""

    QUEUED = "queued"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class SimulationRun:
    """The cached state of a run. ``report`` is set once ``status`` is done."""

    run_id: str
    owner_id: int
    model_slug: str
    season: int
    week: int
    status: RunStatus
    report: SimulationReport | None = None
    error: str = ""


def _run_key(run_id: str) -> str:
    """Return the cache key for a run."""
    return f"simulation:run:{run_id}"


def _active_key(user_id: int) -> str:
    """Return the cache key marking a user's running simulation."""
    return f"simulation:active:{user_id}"


def _rate_key(user_id: int) -> str:
    """Return the cache key counting a user's starts this hour."""
    return f"simulation:rate:{user_id}"


def get_run(run_id: str) -> SimulationRun | None:
    """Return a run, or None if it never existed or has expired."""
    run = cache.get(_run_key(run_id))
    return run if isinstance(run, SimulationRun) else None


def _store(run: SimulationRun) -> None:
    """Save ``run`` for display."""
    cache.set(_run_key(run.run_id), run, RESULT_TTL_SECONDS)


def reserve_slot(user_id: int) -> str | None:
    """Claim the user's one run slot and an hourly start; return why not, or None."""
    if not cache.add(_active_key(user_id), True, ACTIVE_TTL_SECONDS):
        return "One of your simulations is still running. Wait for it to finish."
    # Only starts that got a slot count against the hourly cap.
    cache.add(_rate_key(user_id), 0, _HOUR)
    if cache.incr(_rate_key(user_id)) > MAX_RUNS_PER_HOUR:
        cache.delete(_active_key(user_id))
        return (
            f"You can start {MAX_RUNS_PER_HOUR} simulations an hour. Try again later."
        )
    return None


def start_simulation(
    user: Actor, model: PredictiveModel, season: int, week: int
) -> SimulationRun:
    """Queue a run for the owner. Raises ``SimulationError`` if a cap is reached."""
    require_model_edit(user, model)
    user_id = getattr(user, "pk", 0)
    if (why := reserve_slot(user_id)) is not None:
        raise SimulationError(why)
    run = SimulationRun(
        run_id=secrets.token_urlsafe(12),
        owner_id=user_id,
        model_slug=model.slug,
        season=season,
        week=week,
        status=RunStatus.QUEUED,
    )
    _store(run)
    # Imported here: the task module imports this one.
    from predictions.tasks.run_simulation import run_simulation  # circular import

    run_simulation.enqueue(run_id=run.run_id)
    return run


def execute_run(run_id: str) -> None:
    """Estimate, then grade, a queued run and store the outcome. Frees the slot."""
    run = get_run(run_id)
    if run is None or run.status is not RunStatus.QUEUED:
        return
    try:
        model = PredictiveModel.objects.get(slug=run.model_slug)
        # Two steps on purpose: grading cannot reach back into the estimator.
        estimates = estimate_from_week(model, run.season, run.week)
        report = grade_simulation(estimates)
        done = replace(run, status=RunStatus.DONE, report=report)
    except (SimulationError, PredictiveModel.DoesNotExist) as error:
        logger.info("Simulation %s failed: %s", run_id, error)
        done = replace(run, status=RunStatus.FAILED, error=str(error))
    except Exception:
        logger.exception("Simulation %s crashed", run_id)
        done = replace(
            run, status=RunStatus.FAILED, error="The simulation failed unexpectedly."
        )
    finally:
        cache.delete(_active_key(run.owner_id))
    _store(done)
