"""The raw CFBD response archive (ADR 0005).

Every successful CFBD call is stored gzip-compressed in PostgreSQL, so a stat
can be re-derived later without spending quota. Bodies are deduplicated by
SHA-256: an unchanged resync adds a small ``RawResponse`` row that points at the
body already stored.

Writing never fails a request (``record`` swallows and logs errors). Reading
raises ``ArchiveMissError`` when nothing was archived for a request.
"""

import gzip
import hashlib
import json
import logging
from collections.abc import Mapping
from types import TracebackType
from typing import Self, cast

from django.db import transaction
from django.db.models import Count, OuterRef, Subquery, Sum
from django.db.models.functions import Length

from stats.models import ApiCallLog, RawBody, RawResponse
from stats.services.cfbd_types import JSONValue, ParamValue

logger = logging.getLogger(__name__)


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
) -> RawResponse | None:
    """Archive the body of a successful call; never raises.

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
            )
    except Exception:
        logger.warning(
            "Could not archive the response for %s", call.endpoint, exc_info=True
        )
        return None


def latest(endpoint: str, params: Mapping[str, ParamValue]) -> RawResponse:
    """Return the newest archived response for ``endpoint`` and ``params``.

    Raises:
        ArchiveMissError: If none was archived.
    """
    found = RawResponse.objects.filter(
        endpoint=endpoint, params_hash=params_hash(params)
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
    params. Bodies nothing points at any more are deleted too.
    """
    newest = (
        RawResponse.objects.filter(
            endpoint=OuterRef("endpoint"), params_hash=OuterRef("params_hash")
        )
        .order_by("-fetched_at", "-id")
        .values("pk")[:1]
    )
    stale = (
        RawResponse.objects.exclude(season=current_season)
        .exclude(pk=Subquery(newest))
        .values_list("pk", flat=True)
    )
    with transaction.atomic():
        deleted, _ = RawResponse.objects.filter(pk__in=list(stale)).delete()
        RawBody.objects.annotate(uses=Count("responses")).filter(uses=0).delete()
    if deleted:
        logger.info("Raw archive retention deleted %d responses", deleted)
    return deleted


def season_size(season: int) -> tuple[int, int]:
    """Return ``(compressed, uncompressed)`` bytes of a season's distinct bodies."""
    totals = RawBody.objects.filter(
        pk__in=RawResponse.objects.filter(season=season).values("body")
    ).aggregate(compressed=Sum(Length("body_gz")), raw=Sum("raw_bytes"))
    return int(totals["compressed"] or 0), int(totals["raw"] or 0)
