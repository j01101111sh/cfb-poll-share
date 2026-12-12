"""Tests for the SSRF guard on webhook URLs."""

import pytest

from accounts.services import webhook_targets
from accounts.services.webhook_targets import UnsafeTargetError, check_target


def _resolves_to(monkeypatch: pytest.MonkeyPatch, *addresses: str) -> None:
    """Make every host name resolve to ``addresses``."""
    monkeypatch.setattr(
        webhook_targets, "resolve", lambda host, port: list(addresses)
    )


def test_a_public_https_url_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """The target keeps the host, port, path and the checked address."""
    _resolves_to(monkeypatch, "93.184.216.34")
    target = check_target("https://hooks.example.com/a/b?x=1", allow_private=False)
    assert target.host == "hooks.example.com"
    assert target.port == 443
    assert target.path_and_query == "/a/b?x=1"
    assert target.address == "93.184.216.34"


@pytest.mark.parametrize(
    "address", ["10.0.0.5", "192.168.1.9", "127.0.0.1", "::1", "100.64.0.1"]
)
def test_private_and_loopback_addresses_are_refused(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    """Private, loopback and shared addresses need the explicit opt-in."""
    _resolves_to(monkeypatch, address)
    with pytest.raises(UnsafeTargetError, match="private or loopback"):
        check_target("https://ntfy.home/topic", allow_private=False)


def test_one_private_answer_among_public_ones_refuses_the_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every resolved address is checked, not only the first."""
    _resolves_to(monkeypatch, "93.184.216.34", "10.0.0.5")
    with pytest.raises(UnsafeTargetError):
        check_target("https://mixed.example.com/", allow_private=False)


def test_an_ipv4_mapped_ipv6_address_is_unwrapped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``::ffff:10.0.0.1`` is the private address it wraps."""
    _resolves_to(monkeypatch, "::ffff:10.0.0.1")
    with pytest.raises(UnsafeTargetError):
        check_target("https://sneaky.example.com/", allow_private=False)


def test_private_targets_work_when_staff_allow_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A self-hosted ntfy on the LAN may use plain http."""
    _resolves_to(monkeypatch, "192.168.1.9")
    target = check_target("http://ntfy.home:8080/topic", allow_private=True)
    assert target.port == 8080
    assert target.address == "192.168.1.9"


@pytest.mark.parametrize("address", ["169.254.169.254", "0.0.0.0", "224.0.0.1"])  # noqa: S104  # a refused address in a test
def test_link_local_unspecified_and_multicast_are_always_refused(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    """The cloud metadata address is never reachable, even when private is allowed."""
    _resolves_to(monkeypatch, address)
    with pytest.raises(UnsafeTargetError, match="link-local"):
        check_target("https://x.example.com/", allow_private=True)


@pytest.mark.parametrize(
    "url",
    ["ftp://x.example.com/", "not a url", "https://", "//x.example.com/"],
)
def test_other_schemes_and_junk_are_refused(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    """Only a full http or https URL is accepted."""
    _resolves_to(monkeypatch, "93.184.216.34")
    with pytest.raises(UnsafeTargetError):
        check_target(url, allow_private=False)


def test_plain_http_needs_the_private_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """A public target must use https."""
    _resolves_to(monkeypatch, "93.184.216.34")
    with pytest.raises(UnsafeTargetError, match="https"):
        check_target("http://x.example.com/", allow_private=False)


def test_credentials_in_the_url_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A password belongs in the secret, not the URL."""
    _resolves_to(monkeypatch, "93.184.216.34")
    with pytest.raises(UnsafeTargetError, match="password"):
        check_target("https://user:pw@x.example.com/", allow_private=False)


def test_a_bad_port_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-numeric port is a clear error, not a crash."""
    _resolves_to(monkeypatch, "93.184.216.34")
    with pytest.raises(UnsafeTargetError, match="port"):
        check_target("https://x.example.com:abc/", allow_private=False)


def test_an_unresolvable_host_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A name that does not resolve cannot be used."""
    _resolves_to(monkeypatch)
    with pytest.raises(UnsafeTargetError, match="resolved"):
        check_target("https://nowhere.example.com/", allow_private=False)


def test_resolve_returns_distinct_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real resolver de-duplicates and turns a failure into an empty list."""
    answers = [
        (2, 1, 6, "", ("93.184.216.34", 443)),
        (2, 2, 17, "", ("93.184.216.34", 443)),
    ]
    monkeypatch.setattr(
        webhook_targets.socket, "getaddrinfo", lambda *a, **k: answers
    )
    assert webhook_targets.resolve("x.example.com", 443) == ["93.184.216.34"]

    def fail(*args: object, **kwargs: object) -> None:
        """Pretend the name does not exist."""
        raise webhook_targets.socket.gaierror

    monkeypatch.setattr(webhook_targets.socket, "getaddrinfo", fail)
    assert webhook_targets.resolve("x.example.com", 443) == []
