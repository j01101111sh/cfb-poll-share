"""Re-derive stored stats from the raw response archive with zero CFBD calls."""

from collections.abc import Sequence

from stats.models import SyncRun
from stats.services.raw_archive import ArchiveClient
from stats.services.sync_orchestrator import run_sync


def _archive_client(run_id: int) -> ArchiveClient:
    """Return the archive-backed client; the run id is not needed (no call rows)."""
    return ArchiveClient()


def rederive(
    season: int, week: int | None = None, *, resources: Sequence[str] | None = None
) -> SyncRun:
    """Run the resource syncs for a season from archived bodies.

    The run is a normal ``SyncRun`` (kind ``rederive``) with the same lock,
    ledger and ``sync_completed`` signal, but it skips the budget guard and the
    quota snapshot and sends nothing to CFBD. A request that was never archived
    fails its resource, and the run records it.

    Caveat: rows that did not exist before (a new poll week, say) get their
    ``first_seen_at`` from this run, not from the original fetch. Re-deriving
    existing data changes nothing.
    """
    return run_sync(
        SyncRun.Kind.REDERIVE,
        season,
        week,
        resources=resources,
        client_factory=_archive_client,
    )
