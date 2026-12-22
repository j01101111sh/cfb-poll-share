"""Data for the staff pages that list and inspect logged CFBD API calls.

Everything here reads the local ledger and archive; nothing calls CFBD.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Any

from django.core.paginator import Page, Paginator
from django.db.models import QuerySet
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from core.forms.ops_api_calls import FAILED
from core.services.tables import Column, Table, build_table
from stats.models import ApiCallLog
from stats.services import api_call_preview

PAGE_SIZE = 50


def filter_calls(filters: dict[str, Any]) -> QuerySet[ApiCallLog]:
    """Return the calls matching the cleaned filter values, newest first.

    Empty values are ignored, so an unfiltered request lists everything.
    """
    calls = ApiCallLog.objects.select_related("raw_response")
    if endpoint := filters.get("endpoint"):
        calls = calls.filter(endpoint__icontains=endpoint)
    if outcome := filters.get("outcome"):
        if outcome == FAILED:
            calls = calls.exclude(outcome=ApiCallLog.Outcome.OK)
        else:
            calls = calls.filter(outcome=outcome)
    if (season := filters.get("season")) is not None:
        calls = calls.filter(params__year=season)
    if (run_id := filters.get("sync_run")) is not None:
        calls = calls.filter(sync_run_id=run_id)
    if date_from := filters.get("date_from"):
        start = datetime.combine(date_from, time.min, tzinfo=UTC)
        calls = calls.filter(requested_at__gte=start)
    if date_to := filters.get("date_to"):
        # The "to" day is inclusive, so stop at the start of the next one.
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC)
        calls = calls.filter(requested_at__lt=end)
    return calls


def paginate(calls: QuerySet[ApiCallLog], page_number: str | None) -> Page:
    """Return one page of ``calls``; a bad page number falls back to a valid page."""
    return Paginator(calls, PAGE_SIZE).get_page(page_number)


def build_list_table(calls: list[ApiCallLog]) -> Table:
    """Build the table of calls, each endpoint linked to its detail page."""
    rows = []
    for call in calls:
        url = reverse("core:ops-api-call", args=[call.pk])
        rows.append(
            (
                timezone.localtime(call.requested_at).strftime("%Y-%m-%d %H:%M:%S %Z"),
                format_html(
                    '<a href="{}" class="underline">{}</a>', url, call.endpoint
                ),
                api_call_preview.format_params(call.params),
                "—" if call.status_code is None else call.status_code,
                call.get_outcome_display(),
                _run_link(call),
                f"{call.duration_ms} ms",
            )
        )
    return build_table(
        caption="API calls, newest first (times in UTC)",
        columns=(
            Column(label="Sent"),
            Column(label="Endpoint"),
            Column(label="Params"),
            Column(label="Status", numeric=True),
            Column(label="Outcome"),
            Column(label="Run"),
            Column(label="Took", numeric=True),
        ),
        rows=rows,
        empty_title="No API calls",
        empty_message="No logged call matches these filters.",
        table_id="ops-api-calls",
    )


def _run_link(call: ApiCallLog) -> object:
    """Return a link to the call's sync run, or a dash when it has none."""
    if call.sync_run_id is None:
        return "—"
    return format_html(
        '<a href="{}" class="underline">#{}</a>',
        reverse("core:ops-sync-run", args=[call.sync_run_id]),
        call.sync_run_id,
    )
