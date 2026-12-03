"""Tests for the failure counters and client address helpers."""

from datetime import timedelta

import pytest
from django.test import RequestFactory, override_settings

from accounts.services.client_ip import UNKNOWN_IP, client_ip
from accounts.services.rate_limit import FailureLimit


def make_limit(max_failures: int = 3) -> FailureLimit:
    """Build a small limit for the tests."""
    return FailureLimit(scope="test", max_failures=max_failures, window_seconds=60)


def test_blocks_at_the_limit_and_not_before() -> None:
    """The subject is blocked once it has ``max_failures`` failures."""
    limit = make_limit()
    for _ in range(2):
        limit.record("a")
    assert not limit.is_blocked("a")
    limit.record("a")
    assert limit.is_blocked("a")


def test_subjects_and_scopes_are_independent() -> None:
    """One subject's failures do not count against another or another scope."""
    limit = make_limit(1)
    other_scope = FailureLimit(scope="other", max_failures=1, window_seconds=60)
    limit.record("a")
    assert limit.is_blocked("a")
    assert not limit.is_blocked("b")
    assert not other_scope.is_blocked("a")


def test_clear_forgets_failures() -> None:
    """``clear`` resets the count."""
    limit = make_limit(1)
    limit.record("a")
    limit.clear("a")
    assert not limit.is_blocked("a")


def test_window_is_fixed_from_the_first_failure(clock) -> None:  # noqa: ANN001  # time-machine traveller has no stub
    """Later failures do not push the end of the lockout out."""
    limit = make_limit(2)
    limit.record("a")
    clock.shift(timedelta(seconds=40))
    limit.record("a")
    assert limit.is_blocked("a")
    clock.shift(timedelta(seconds=21))
    assert not limit.is_blocked("a")


def test_raw_subject_is_not_in_the_key() -> None:
    """Keys carry a hash, so odd or sensitive text is safe in the cache."""
    assert "secret-name" not in make_limit()._key(
        "secret-name"
    )  # checking the key format


def test_record_recovers_if_the_key_expires_mid_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A key that vanishes between add and incr starts a new window."""
    from django.core.cache import cache

    def vanish(key: str, delta: int = 1) -> int:
        """Behave like Redis when the key just expired."""
        raise ValueError(key)

    monkeypatch.setattr(cache, "incr", vanish)
    assert make_limit().record("a") == 1


def test_client_ip_uses_the_connecting_address_by_default(rf: RequestFactory) -> None:
    """A forged header is ignored when no proxy is trusted."""
    request = rf.get("/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="1.2.3.4")
    assert client_ip(request) == "10.0.0.5"


@override_settings(TRUSTED_PROXY_HOPS=1)
def test_client_ip_takes_the_address_the_proxy_appended(rf: RequestFactory) -> None:
    """With one proxy, the rightmost entry counts, not what the client sent."""
    request = rf.get(
        "/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="6.6.6.6, 203.0.113.7"
    )
    assert client_ip(request) == "203.0.113.7"


@override_settings(TRUSTED_PROXY_HOPS=2)
def test_client_ip_counts_hops_from_the_right(rf: RequestFactory) -> None:
    """With two proxies, the second from the right is the client."""
    request = rf.get(
        "/",
        REMOTE_ADDR="10.0.0.5",
        HTTP_X_FORWARDED_FOR="9.9.9.9, 203.0.113.7, 10.0.0.2",
    )
    assert client_ip(request) == "203.0.113.7"


@override_settings(TRUSTED_PROXY_HOPS=2)
def test_client_ip_falls_back_when_the_header_is_short(rf: RequestFactory) -> None:
    """A missing or short header means the setting is wrong; use the socket."""
    request = rf.get("/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="203.0.113.7")
    assert client_ip(request) == "10.0.0.5"
    assert client_ip(rf.get("/", REMOTE_ADDR="10.0.0.5")) == "10.0.0.5"


def test_client_ip_without_remote_addr(rf: RequestFactory) -> None:
    """A request with no address still gets a stable bucket."""
    request = rf.get("/")
    request.META.pop("REMOTE_ADDR", None)
    assert client_ip(request) == UNKNOWN_IP
