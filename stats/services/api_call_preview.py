"""Human-readable views of logged CFBD calls and their archived responses.

Shared by the ops run page and the admin, so both show a response the same way:
decoded from its gzip storage and pretty-printed, cut at a preview limit so a
season-sized body never floods a page.
"""

import gzip
import json
import logging
from dataclasses import dataclass

from stats.models import ApiCallLog, RawBody, RawResponse

logger = logging.getLogger(__name__)

# Characters of pretty-printed JSON shown before the preview is cut.
PREVIEW_LIMIT = 50_000


@dataclass(frozen=True, slots=True, kw_only=True)
class BodyPreview:
    """A pretty-printed response body, possibly cut short."""

    text: str
    # Characters of the full pretty-printed body.
    total_chars: int
    truncated: bool


def preview_body(response: RawResponse, limit: int = PREVIEW_LIMIT) -> BodyPreview:
    """Decode and pretty-print the body of ``response``, cut at ``limit`` characters."""
    return preview_body_bytes(response.body, limit)


def body_text(body: RawBody) -> str:
    """Return the whole stored body as text, exactly as CFBD sent it."""
    # Re-read by key: callers often hold the row with the bytes deferred.
    payload = RawBody.objects.only("body_gz").get(pk=body.pk).body_gz
    return gzip.decompress(bytes(payload)).decode("utf-8", errors="replace")


def preview_body_bytes(body: RawBody, limit: int = PREVIEW_LIMIT) -> BodyPreview:
    """Decode and pretty-print a stored body, cut at ``limit`` characters.

    A body that is not valid JSON or UTF-8 is shown as decoded text instead of
    raising, because this runs while someone is diagnosing a bad response.
    """
    raw = body_text(body)
    try:
        text = json.dumps(json.loads(raw), indent=2, ensure_ascii=False)
    except ValueError:
        logger.debug("Archived body %s is not JSON", body.pk)
        text = raw
    return BodyPreview(
        text=text[:limit], total_chars=len(text), truncated=len(text) > limit
    )


def format_params(params: object) -> str:
    """Return query params as ``key=value`` pairs on one line, sorted by key."""
    if not isinstance(params, dict) or not params:
        return "—"
    return ", ".join(f"{key}={value}" for key, value in sorted(params.items()))


def calls_for_run(run_id: int) -> list[ApiCallLog]:
    """Return every logged call of a sync run in the order they were sent."""
    return list(
        ApiCallLog.objects.filter(sync_run_id=run_id)
        .select_related("raw_response")
        .order_by("requested_at", "id")
    )
