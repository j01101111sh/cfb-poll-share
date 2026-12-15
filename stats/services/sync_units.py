"""Track the finished and failed units inside one resource of a sync run.

A resource that loops over many requests (one per week, one per game) reports
each one here. The orchestrator carries finished units over to the run that
resumes a failed one, so the resume repeats only the units that errored or were
never reached.
"""

import logging
from collections.abc import Sequence

from stats.models import SyncRun

logger = logging.getLogger(__name__)

# Longest error text kept for one failed unit.
_MAX_UNIT_ERROR_LENGTH = 300
# How many failed units an error message names before it says "and N more".
_MAX_NAMED_UNITS = 5


class PartialSyncError(Exception):
    """A resource finished every unit it could but some failed.

    Raised after the loop, so the run fails at that resource and a resume
    retries just the failed units.
    """

    def __init__(self, resource: str, failed: Sequence[str], total: int) -> None:
        """Name the resource and the units that failed."""
        named = ", ".join(failed[:_MAX_NAMED_UNITS])
        extra = len(failed) - _MAX_NAMED_UNITS
        suffix = f" and {extra} more" if extra > 0 else ""
        super().__init__(
            f"{resource}: {len(failed)} of {total} units failed ({named}{suffix})"
        )
        self.resource = resource
        self.failed = tuple(failed)


class UnitProgress:
    """Finished and failed units of each resource, stored on a ``SyncRun``."""

    def __init__(self, run: SyncRun) -> None:
        """Read progress from ``run``; changes are saved to it as they happen."""
        self._run = run

    def is_done(self, resource: str, unit: str) -> bool:
        """Return whether ``unit`` of ``resource`` finished in this run or one it resumes."""
        return unit in self._run.completed_units.get(resource, [])

    def mark_done(self, resource: str, unit: str) -> None:
        """Record ``unit`` as finished and clear any earlier failure of it."""
        done = self._run.completed_units.setdefault(resource, [])
        if unit not in done:
            done.append(unit)
        failed = self._run.failed_units.get(resource, {})
        failed.pop(unit, None)
        self._save()

    def mark_failed(self, resource: str, unit: str, error: str) -> None:
        """Record why ``unit`` failed, for the run page and the restart."""
        failed = self._run.failed_units.setdefault(resource, {})
        failed[unit] = error[:_MAX_UNIT_ERROR_LENGTH]
        logger.warning("Sync unit %s of %s failed: %s", unit, resource, error)
        self._save()

    def failed(self, resource: str) -> list[str]:
        """Return the failed units of ``resource`` in the order they failed."""
        return list(self._run.failed_units.get(resource, {}))

    def _save(self) -> None:
        """Write both fields without touching the rest of the run."""
        # An update, not run.save(): staff may set cancel_requested meanwhile.
        SyncRun.objects.filter(pk=self._run.pk).update(
            completed_units=self._run.completed_units,
            failed_units=self._run.failed_units,
        )
