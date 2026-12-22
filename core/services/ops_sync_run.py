"""Data for the page that lists the API calls of one sync run."""

from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from core.services.tables import Column, Table, build_table
from stats.models import SyncRun
from stats.services import api_call_preview


def build_calls_table(run: SyncRun) -> Table:
    """Build the table of calls a run made, oldest first, each linked to its detail."""
    rows = []
    for call in api_call_preview.calls_for_run(run.pk):
        url = reverse("core:ops-sync-call", args=[run.pk, call.pk])
        rows.append(
            (
                timezone.localtime(call.requested_at).strftime("%H:%M:%S %Z"),
                format_html(
                    '<a href="{}" class="underline">{}</a>', url, call.endpoint
                ),
                api_call_preview.format_params(call.params),
                "—" if call.status_code is None else call.status_code,
                call.get_outcome_display(),
                call.attempt,
                f"{call.duration_ms} ms",
                call.error or "—",
            )
        )
    return build_table(
        caption="API calls of this run (times in UTC)",
        columns=(
            Column(label="Sent", numeric=True),
            Column(label="Endpoint"),
            Column(label="Params"),
            Column(label="Status", numeric=True),
            Column(label="Outcome"),
            Column(label="Try", numeric=True),
            Column(label="Took", numeric=True),
            Column(label="Error"),
        ),
        rows=rows,
        empty_title="No API calls",
        empty_message="This run has not called CFBD, or its calls were pruned.",
        table_id="ops-run-calls",
    )
