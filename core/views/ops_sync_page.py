"""The staff-only manual sync and backfill wizard page, and its progress panel."""

from dataclasses import dataclass
from typing import Any, override

from django.forms import Form
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from core.forms.backfill_sync import BackfillSyncForm
from core.forms.manual_sync import ManualSyncForm
from core.services.ops_coverage import coverage_grid
from core.services.ops_sync import NOTICES, start_blockers, worker_is_stale
from core.views.htmx_partial import HtmxTemplateView
from core.views.ops_access import StaffOnlyMixin
from stats.models import SyncRun
from stats.services import manual_sync, queued_jobs
from stats.services.run_progress import RunProgress, run_progress
from stats.services.sync_registry import registry


@dataclass(frozen=True, slots=True)
class ResourceState:
    """One resource of a running sync and whether it has finished."""

    name: str
    # "done", "running" (the one in progress) or "pending".
    state: str


@dataclass(frozen=True, slots=True)
class RunningRow:
    """A running sync and how far it has got."""

    run: SyncRun
    done: int
    total: int
    percent: int
    progress: RunProgress
    resources: tuple[ResourceState, ...]


def _resource_states(run: SyncRun, names: list[str]) -> tuple[ResourceState, ...]:
    """Mark each resource done, running (the first unfinished) or pending."""
    states: list[ResourceState] = []
    running_marked = False
    for name in names:
        if name in run.completed_resources:
            states.append(ResourceState(name, "done"))
        elif not running_marked:
            states.append(ResourceState(name, "running"))
            running_marked = True
        else:
            states.append(ResourceState(name, "pending"))
    return tuple(states)


def running_rows() -> list[RunningRow]:
    """Describe each running sync by resources finished over resources to run."""
    names = registry.names()
    total = len(names)
    return [
        RunningRow(
            run=run,
            done=len(run.completed_resources),
            total=total,
            percent=min(100, 100 * len(run.completed_resources) // max(total, 1)),
            progress=run_progress(run),
            resources=_resource_states(run, names),
        )
        for run in manual_sync.running_runs()
    ]


def render_sync_page(
    request: HttpRequest, *, status: int = 400, **forms: Form
) -> HttpResponse:
    """Render the page with bound forms (to show their errors) in place of fresh ones."""
    context: dict[str, Any] = {
        "manual_form": ManualSyncForm(),
        "backfill_form": BackfillSyncForm(),
        "notice": "",
        "blockers": start_blockers(),
        "running": running_rows(),
        "coverage": coverage_grid(),
    }
    context.update(forms)
    return render(request, "core/ops_sync.html", context, status=status)


class OpsSyncView(StaffOnlyMixin, HtmxTemplateView):
    """Forms to sync now, re-sync a week or backfill, with live progress."""

    template_name = "core/ops_sync.html"
    partial_name = "running_panel"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the forms, any notice and the running syncs."""
        context = super().get_context_data(**kwargs)
        context.setdefault("manual_form", ManualSyncForm())
        context.setdefault("backfill_form", BackfillSyncForm())
        context["blockers"] = start_blockers()
        context["notice"] = NOTICES.get(str(self.request.GET.get("notice", "")), "")
        context["running"] = running_rows()
        context["queued"] = queued_jobs.list_queued()
        context["worker_stale"] = worker_is_stale()
        context["coverage"] = coverage_grid()
        return context


class OpsSyncRunningView(OpsSyncView):
    """Serve just the progress panel for htmx to swap in."""

    template_name = "core/ops_sync.html"
