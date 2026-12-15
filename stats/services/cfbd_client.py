"""The one place that talks to the CollegeFootballData API.

Every request is logged as an ``ApiCallLog`` row, so call volume against the
1,000-a-month free tier is always known. Page requests must never reach this
module; only background syncs use it.

Retry rules:

* 5xx responses and network errors (timeouts, connection failures) are retried
  with exponential backoff, up to ``max_retries`` times.
* A 429 is final: the quota is recorded as exhausted until it resets, and the
  client sends nothing more until then. There is no retry loop.
* Other 4xx responses (bad key, bad parameters) fail at once.

Never call this inside ``transaction.atomic()`` that may roll back, or the log
rows of the failed work are rolled back with it.
"""

import logging
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from types import TracebackType
from typing import Protocol, Self, cast

import httpx
from django.conf import settings
from django.utils import timezone

from core.log.redaction import register_secret
from core.services import runtime_settings
from stats.models import ApiCallLog
from stats.services import cfbd_quota, raw_archive
from stats.services.cfbd_errors import (
    CfbdNoContentError,
    CfbdNotConfiguredError,
    CfbdQuotaExhaustedError,
    CfbdRequestError,
)
from stats.services.cfbd_types import JSONValue as JSONValue  # re-exported
from stats.services.cfbd_types import ParamValue as ParamValue  # re-exported

logger = logging.getLogger(__name__)


class ResponseSource(Protocol):
    """Anything that answers CFBD requests: the live client or the archive."""

    def get(
        self, endpoint: str, params: Mapping[str, ParamValue] | None = None
    ) -> JSONValue:
        """Return the decoded JSON body for ``endpoint``."""
        ...

    def __enter__(self) -> Self:
        """Return the source for use in a ``with`` block."""
        ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Release the source."""
        ...


# Longest stored error text, matching ``ApiCallLog.error``.
_MAX_ERROR_LENGTH = 200


class CfbdClient:
    """A typed, logging client for the CFBD API.

    Use it as a context manager so the connection pool is closed:

        with build_client(sync_run_id=run.pk) as client:
            games = client.get("/games", {"year": 2026, "week": 1})
    """

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout_seconds: float = 30,
        max_retries: int = 3,
        backoff_seconds: float = 2,
        sync_run_id: int | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Create the client.

        Args:
            api_key: The CFBD bearer token. It is registered for log redaction.
            base_url: API root, for example ``https://api.collegefootballdata.com``.
            timeout_seconds: Per-request timeout.
            max_retries: Retries after a 5xx or network error.
            backoff_seconds: Wait before the first retry, doubled each time.
            sync_run_id: The sync run to stamp on every log row.
            transport: An httpx transport; tests pass a ``MockTransport``.
            sleep: Called between retries; tests pass a no-op.

        Raises:
            CfbdNotConfiguredError: If ``api_key`` is empty.
        """
        if not api_key:
            raise CfbdNotConfiguredError("CFBD_API_KEY is not set")
        register_secret(api_key)
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._sync_run_id = sync_run_id
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=base_url,
            timeout=timeout_seconds,
            transport=transport,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
            },
        )

    def __enter__(self) -> Self:
        """Return the client for use in a ``with`` block."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the connection pool."""
        self.close()

    def close(self) -> None:
        """Close the connection pool."""
        self._http.close()

    def get(
        self, endpoint: str, params: Mapping[str, ParamValue] | None = None
    ) -> JSONValue:
        """Request ``endpoint`` and return the decoded JSON body.

        Args:
            endpoint: Path such as ``/games``.
            params: Query parameters. ``None`` values are dropped.

        Raises:
            CfbdQuotaExhaustedError: If the quota is spent, before any request
                or because this request got a 429.
            CfbdNoContentError: If CFBD answers 204 (no data for this request).
            CfbdRequestError: On a 4xx, an invalid body or when retries run out.
        """
        query = {k: v for k, v in (params or {}).items() if v is not None}
        until = cfbd_quota.exhausted_until(timezone.now())
        if until is not None:
            raise CfbdQuotaExhaustedError(until)

        attempt = 0
        while True:
            attempt += 1
            result = self._attempt(endpoint, query, attempt)
            if isinstance(result, CfbdRequestError):
                if attempt > self._max_retries:
                    raise result
                delay = self._backoff_seconds * 2 ** (attempt - 1)
                logger.warning(
                    "CFBD %s failed (attempt %d), retrying in %.1fs",
                    endpoint,
                    attempt,
                    delay,
                )
                self._sleep(delay)
                continue
            return result

    def _attempt(
        self, endpoint: str, query: dict[str, ParamValue], attempt: int
    ) -> JSONValue | CfbdRequestError:
        """Send one request, log it, and return the body or a retryable error.

        Final failures (4xx, 429, invalid body) raise instead of returning.
        """
        requested_at = timezone.now()
        started = time.perf_counter()
        try:
            response = self._http.get(endpoint, params=query)
        except httpx.TransportError as exc:
            self._log(
                requested_at,
                endpoint,
                query,
                attempt,
                started,
                outcome=ApiCallLog.Outcome.NETWORK_ERROR,
                error=type(exc).__name__,
            )
            return CfbdRequestError(f"CFBD {endpoint}: {type(exc).__name__}")

        status = response.status_code
        size = len(response.content)

        def log(outcome: ApiCallLog.Outcome, error: str = "") -> ApiCallLog:
            """Write this attempt's row and return it."""
            return self._log(
                requested_at,
                endpoint,
                query,
                attempt,
                started,
                outcome=outcome,
                status_code=status,
                response_bytes=size,
                error=error,
            )

        def log_failure(outcome: ApiCallLog.Outcome, error: str = "") -> None:
            """Write the row, then keep the body so the inspector can show why."""
            row = log(outcome, error)
            raw_archive.record_failure(
                row, query, response.content, response.headers.get("content-type", "")
            )

        if status == httpx.codes.TOO_MANY_REQUESTS:
            log_failure(ApiCallLog.Outcome.RATE_LIMITED)
            until = _reset_time(response, requested_at)
            cfbd_quota.mark_exhausted(until, requested_at)
            raise CfbdQuotaExhaustedError(until)
        if status >= httpx.codes.INTERNAL_SERVER_ERROR:
            log_failure(ApiCallLog.Outcome.HTTP_ERROR, _error_snippet(response))
            return CfbdRequestError(
                f"CFBD {endpoint}: HTTP {status}", status_code=status
            )
        if status >= httpx.codes.BAD_REQUEST:
            log_failure(ApiCallLog.Outcome.HTTP_ERROR, _error_snippet(response))
            raise CfbdRequestError(
                f"CFBD {endpoint}: HTTP {status}", status_code=status
            )
        if status == httpx.codes.NO_CONTENT:
            # CFBD has nothing for this request (an empty body, not bad JSON).
            log(ApiCallLog.Outcome.OK)
            raise CfbdNoContentError(
                f"CFBD {endpoint}: HTTP 204, no data", status_code=status
            )
        try:
            body = cast("JSONValue", response.json())
        except ValueError:
            log_failure(ApiCallLog.Outcome.INVALID_BODY, "Body is not valid JSON")
            raise CfbdRequestError(
                f"CFBD {endpoint}: body is not valid JSON", status_code=status
            ) from None
        row = log(ApiCallLog.Outcome.OK)
        # A failed write is logged and ignored: it must not fail the call.
        raw_archive.record(row, query, response.content)
        return body

    def _log(
        self,
        requested_at: datetime,
        endpoint: str,
        query: dict[str, ParamValue],
        attempt: int,
        started: float,
        *,
        outcome: ApiCallLog.Outcome,
        status_code: int | None = None,
        response_bytes: int = 0,
        error: str = "",
    ) -> ApiCallLog:
        """Write one ``ApiCallLog`` row for an attempt and return it."""
        return ApiCallLog.objects.create(
            requested_at=requested_at,
            endpoint=endpoint,
            params=query,
            status_code=status_code,
            outcome=outcome,
            attempt=attempt,
            duration_ms=round((time.perf_counter() - started) * 1000),
            response_bytes=response_bytes,
            error=error[:_MAX_ERROR_LENGTH],
            sync_run_id=self._sync_run_id,
        )


def _error_snippet(response: httpx.Response) -> str:
    """Return the start of an error response's body, so the log says why it failed.

    CFBD explains a 400 in the body. Only the text is kept (the API key travels
    in a header), on one line and short enough for ``ApiCallLog.error``.
    """
    text = " ".join(response.text.split())
    return f"HTTP {response.status_code}: {text}" if text else ""


def _reset_time(response: httpx.Response, now: datetime) -> datetime:
    """Return when to resume after a 429: ``Retry-After`` seconds, else next month."""
    raw = response.headers.get("Retry-After", "")
    if raw.isdigit() and int(raw) > 0:
        return now + timedelta(seconds=int(raw))
    return cfbd_quota.next_reset(now)


def build_client(
    *,
    sync_run_id: int | None = None,
    max_retries: int | None = None,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> CfbdClient:
    """Return a client configured from settings and the saved ``CFBD_API_KEY``.

    ``max_retries`` overrides ``CFBD_MAX_RETRIES``; 0 sends each request once.

    Raises:
        CfbdNotConfiguredError: If no API key is set.
    """
    return CfbdClient(
        api_key=runtime_settings.get_str("CFBD_API_KEY"),
        base_url=settings.CFBD_BASE_URL,
        timeout_seconds=settings.CFBD_TIMEOUT_SECONDS,
        max_retries=settings.CFBD_MAX_RETRIES if max_retries is None else max_retries,
        backoff_seconds=settings.CFBD_RETRY_BACKOFF_SECONDS,
        sync_run_id=sync_run_id,
        transport=transport,
        sleep=sleep,
    )
