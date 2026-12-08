"""Helpers for the N+1 and server-time checks in ``core/tests/test_performance.py``."""

from collections.abc import Callable
from time import perf_counter

from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext


def count_queries(
    client: Client, url: str, params: dict[str, str] | None = None
) -> int:
    """Return how many queries one successful GET of ``url`` runs."""
    with CaptureQueriesContext(connection) as captured:
        response = client.get(url, params or {})
    assert response.status_code == 200, f"{url} answered {response.status_code}"
    return len(captured)


def assert_no_n_plus_one(
    client: Client,
    url: str,
    grow: Callable[[int], None],
    *,
    params: dict[str, str] | None = None,
    ceiling: int,
    extra_rows: int = 6,
) -> int:
    """Check that a list page runs the same queries for more rows.

    The page is requested once, ``grow(extra_rows)`` adds that many more rows
    of whatever the page lists, and it is requested again. A page that queries
    once per row would run more queries the second time. A warm-up request
    comes first so one-off work (content types, caches) is not counted.
    Returns the query count, which must also stay at or below ``ceiling``.
    """
    count_queries(client, url, params)
    before = count_queries(client, url, params)
    grow(extra_rows)
    after = count_queries(client, url, params)
    assert after == before, f"{url} ran {before} queries, then {after} with more rows"
    assert after <= ceiling, f"{url} ran {after} queries; the ceiling is {ceiling}"
    return after


def best_of(client: Client, url: str, params: dict[str, str] | None = None) -> float:
    """Return the fastest of three requests to ``url`` in seconds.

    The best of three keeps a busy CI worker from failing a budget that the
    page meets.
    """
    timings: list[float] = []
    for _ in range(3):
        started = perf_counter()
        response = client.get(url, params or {})
        timings.append(perf_counter() - started)
        assert response.status_code == 200
    return min(timings)
