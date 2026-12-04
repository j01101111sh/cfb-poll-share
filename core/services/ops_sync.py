"""Data for the manual sync and backfill wizard pages.

Turns the priced plans from the stats services into what the confirmation
page shows: a few labelled rows, the total, the quota and whether it fits.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from stats.services import backfill, manual_sync
from stats.services.sync_registry import registry

NOTICES = {
    "manual": "Sync started. Progress shows below.",
    "backfill": "Backfill started. Progress shows below.",
    "cancelled": "Cancel requested. The run stops before its next resource.",
    "idle": "Nothing is running.",
    "busy": "A sync is already running. Wait for it or cancel it first.",
}


@dataclass(frozen=True, slots=True)
class ConfirmRow:
    """One line of a confirmation: a label and the calls it costs."""

    label: str
    calls: int
    note: str = ""


@dataclass(frozen=True, slots=True)
class Confirmation:
    """What staff must see before a sync starts."""

    heading: str
    rows: tuple[ConfirmRow, ...]
    total: int
    used: int
    limit: int
    spendable: int
    fits: bool
    # False when the plan has nothing to do or does not fit.
    can_confirm: bool
    message: str = ""
    hidden: tuple[tuple[str, str], ...] = field(default_factory=tuple)


def manual_confirmation(season: int, week: int | None) -> Confirmation:
    """Price an incremental sync (or a one-week re-sync) for the confirm page."""
    estimate = manual_sync.estimate_manual_sync(season, week)
    scope = f"season {season}" + (f" week {week}" if week is not None else "")
    rows = (
        *(
            ConfirmRow(name, registry.get(name).season_calls)
            for name in registry.names()
        ),
        ConfirmRow("quota snapshot", backfill.SNAPSHOT_CALLS),
    )
    return Confirmation(
        heading=f"Sync {scope}",
        rows=rows,
        total=estimate.calls,
        used=estimate.used,
        limit=estimate.limit,
        spendable=estimate.spendable,
        fits=estimate.fits,
        can_confirm=estimate.fits,
        message=(
            "A single week usually costs less than this upper bound."
            if week is not None
            else ""
        ),
        hidden=(("season", str(season)), ("week", "" if week is None else str(week))),
    )


def backfill_confirmation(spec: str, resources: Sequence[str]) -> Confirmation:
    """Price a backfill of ``spec`` for the confirm page."""
    seasons = backfill.parse_seasons(spec)
    plan = backfill.build_plan(seasons, resources=resources)
    rows = tuple(
        ConfirmRow(
            str(season.season),
            season.calls,
            "already loaded, skipped" if season.loaded else "",
        )
        for season in plan.seasons
    )
    if plan.total_calls == 0:
        message = "Nothing to do: every season is already loaded."
    elif not plan.fits:
        message = (
            f"This needs {plan.total_calls} calls but only {plan.spendable} fit "
            f"before the {plan.reserve}-call reserve. Pick fewer seasons."
        )
    else:
        message = (
            f"The {plan.reserve}-call reserve for locking and grading stays untouched."
        )
    return Confirmation(
        heading="Backfill " + ", ".join(str(s.season) for s in plan.seasons),
        rows=rows,
        total=plan.total_calls,
        used=plan.used,
        limit=plan.limit,
        spendable=plan.spendable,
        fits=plan.fits,
        can_confirm=plan.fits and plan.total_calls > 0,
        message=message,
        hidden=(("seasons", spec), *(("resources", name) for name in resources)),
    )
