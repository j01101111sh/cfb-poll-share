"""The raw CFBD response archive (ADR 0005).

Every successful CFBD call is stored gzip-compressed in PostgreSQL, so a stat
can be re-derived later without spending quota. Bodies are deduplicated by
SHA-256: an unchanged resync adds a small ``RawResponse`` row that points at the
body already stored.

Unsuccessful calls that came back with a body are archived too (``ok=False``),
only so the ops inspector can show why CFBD refused. They are capped in size,
kept for a short time, and never returned by ``latest`` or ``ArchiveClient``.

Writing never fails a request (``record`` swallows and logs errors). Reading
raises ``ArchiveMissError`` when nothing was archived for a request.
"""

import gzip
import hashlib
import json
import logging
from collections.abc import Mapping
from datetime import timedelta
from types import TracebackType
from typing import ClassVar, Self, cast

from django.db import transaction
from django.db.models import Count, OuterRef, Subquery, Sum
from django.db.models.functions import Length
from django.utils import timezone

from core.services import runtime_settings
from stats.models import ApiCallLog, RawBody, RawResponse
from stats.services.cfbd_types import JSONValue, ParamValue

logger = logging.getLogger(__name__)

# Longest failed body stored, in bytes before compression. Longer ones are cut.
ERROR_BODY_MAX_BYTES = 64 * 1024
# Newest failures kept per endpoint and params, whatever their age.
ERROR_KEEP_PER_REQUEST = 5


class ArchiveMissError(LookupError):
    """No archived response exists for the requested endpoint and params."""


def params_hash(params: Mapping[str, ParamValue]) -> str:
    """Return a stable hash of query params, whatever order they were given in."""
    canonical = json.dumps(dict(params), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _season_of(params: Mapping[str, ParamValue]) -> int | None:
    """Return the ``year`` param as an int, or None when the call has none."""
    year = params.get("year")
    if isinstance(year, int) and not isinstance(year, bool):
        return year
    return None


def record(
    call: ApiCallLog,
    params: Mapping[str, ParamValue],
    body: bytes,
    *,
    ok: bool = True,
    content_type: str = "",
    truncated: bool = False,
) -> RawResponse | None:
    """Archive the body of a call; never raises.

    The write runs in its own savepoint, so a failure cannot poison a caller's
    transaction. Any error is logged and None is returned: the archive is a
    convenience and must not fail a call or a sync.
    """
    try:
        with transaction.atomic():
            digest = hashlib.sha256(body).hexdigest()
            stored, _ = RawBody.objects.get_or_create(
                sha256=digest,
                defaults={
                    "body_gz": gzip.compress(body, mtime=0),
                    "raw_bytes": len(body),
                },
            )
            return RawResponse.objects.create(
                call=call,
                endpoint=call.endpoint,
                params_hash=params_hash(params),
                season=_season_of(params),
                sha256=digest,
                body=stored,
                fetched_at=call.requested_at,
                ok=ok,
                status_code=call.status_code,
                content_type=content_type[:100],
                truncated=truncated,
            )
    except Exception:
        logger.warning(
            "Could not archive the response for %s", call.endpoint, exc_info=True
        )
        return None


def record_failure(
    call: ApiCallLog,
    params: Mapping[str, ParamValue],
    body: bytes,
    content_type: str = "",
) -> RawResponse | None:
    """Archive the body of an unsuccessful call; never raises.

    An empty body (such as an HTTP 204) has nothing to show and is skipped.
    A body over ``ERROR_BODY_MAX_BYTES`` is cut and flagged ``truncated``.
    The request, and so the API key in its headers, is never stored.
    """
    if not body:
        return None
    truncated = len(body) > ERROR_BODY_MAX_BYTES
    if truncated:
        logger.warning(
            "Failed %s body is %d bytes; storing the first %d",
            call.endpoint,
            len(body),
            ERROR_BODY_MAX_BYTES,
        )
        body = body[:ERROR_BODY_MAX_BYTES]
    return record(
        call, params, body, ok=False, content_type=content_type, truncated=truncated
    )


def latest(endpoint: str, params: Mapping[str, ParamValue]) -> RawResponse:
    """Return the newest archived response for ``endpoint`` and ``params``.

    Raises:
        ArchiveMissError: If none was archived.
    """
    # ok only: a failed call's body is never data.
    found = RawResponse.objects.filter(
        endpoint=endpoint, params_hash=params_hash(params), ok=True
    ).first()
    if found is None:
        raise ArchiveMissError(f"No archived response for {endpoint} {dict(params)}")
    return found


def read_body(response: RawResponse) -> JSONValue:
    """Decompress and decode the body of an archived response."""
    payload = RawBody.objects.only("body_gz").get(pk=response.body_id).body_gz
    return cast("JSONValue", json.loads(gzip.decompress(bytes(payload))))


class ArchiveClient:
    """A stand-in for ``CfbdClient`` that answers from the archive.

    It sends no request and writes no ``ApiCallLog`` row, so a sync that uses it
    costs zero CFBD calls. Pass it as the ``client_factory`` of ``run_sync``
    (see ``rederive``).
    """

    # Reads the archive, so a sync need not space its requests out for CFBD.
    paces_calls: ClassVar[bool] = False

    def get(
        self, endpoint: str, params: Mapping[str, ParamValue] | None = None
    ) -> JSONValue:
        """Return the newest archived body for the request.

        ``None`` params are dropped, as the real client does.

        Raises:
            ArchiveMissError: If the request was never archived.
        """
        query = {k: v for k, v in (params or {}).items() if v is not None}
        return read_body(latest(endpoint, query))

    def __enter__(self) -> Self:
        """Return the client for use in a ``with`` block."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Nothing to close."""


def prune(current_season: int) -> int:
    """Apply the retention rule and return how many responses were deleted.

    The current season keeps every response. Older seasons, and calls with no
    season (``/conferences``), keep only the newest response per endpoint and
    params. Bodies nothing points at any more are deleted too. Failed calls
    follow ``prune_failures`` instead.
    """
    newest = (
        RawResponse.objects.filter(
            endpoint=OuterRef("endpoint"), params_hash=OuterRef("params_hash"), ok=True
        )
        .order_by("-fetched_at", "-id")
        .values("pk")[:1]
    )
    stale = (
        RawResponse.objects.filter(ok=True)
        .exclude(season=current_season)
        .exclude(pk=Subquery(newest))
        .values_list("pk", flat=True)
    )
    with transaction.atomic():
        deleted, _ = RawResponse.objects.filter(pk__in=list(stale)).delete()
        deleted += _prune_failures()
        RawBody.objects.annotate(uses=Count("responses")).filter(uses=0).delete()
    if deleted:
        logger.info("Raw archive retention deleted %d responses", deleted)
    return deleted


def season_size(season: int) -> tuple[int, int]:
    """Return ``(compressed, uncompressed)`` bytes of a season's distinct bodies."""
    totals = RawBody.objects.filter(
        pk__in=RawResponse.objects.filter(season=season, ok=True).values("body")
    ).aggregate(compressed=Sum(Length("body_gz")), raw=Sum("raw_bytes"))
    return int(totals["compressed"] or 0), int(totals["raw"] or 0)


def _prune_failures() -> int:
    """Apply the failure retention rules and return how many rows were deleted.

    A failure goes when it is older than ``RAW_ERROR_RETENTION_DAYS``, when it
    is not among the newest ``ERROR_KEEP_PER_REQUEST`` for its endpoint and
    params, or when the newest-first running total of distinct stored bytes
    passes ``RAW_ERROR_ARCHIVE_MAX_MB``. Runs inside ``prune``'s transaction.
    """
    cutoff = timezone.now() - timedelta(
        days=runtime_settings.get_int("RAW_ERROR_RETENTION_DAYS")
    )
    cap = runtime_settings.get_int("RAW_ERROR_ARCHIVE_MAX_MB") * 1024 * 1024
    rows = (
        RawResponse.objects.filter(ok=False)
        .annotate(stored=Length("body__body_gz"))
        .order_by("-fetched_at", "-id")
        .values_list("pk", "endpoint", "params_hash", "fetched_at", "body_id", "stored")
    )
    per_request: dict[tuple[str, str], int] = {}
    seen_bodies: set[int] = set()
    total = 0
    doomed: list[int] = []
    for pk, endpoint, phash, fetched_at, body_id, stored in rows:
        count = per_request.get((endpoint, phash), 0) + 1
        per_request[(endpoint, phash)] = count
        # A body shared with a newer row is already counted against the cap.
        added = 0 if body_id in seen_bodies else int(stored or 0)
        if fetched_at < cutoff or count > ERROR_KEEP_PER_REQUEST or total + added > cap:
            doomed.append(pk)
            continue
        seen_bodies.add(body_id)
        total += added
    if not doomed:
        return 0
    deleted, _ = RawResponse.objects.filter(pk__in=doomed).delete()
    logger.info("Raw archive retention deleted %d failed responses", deleted)
    return deleted
