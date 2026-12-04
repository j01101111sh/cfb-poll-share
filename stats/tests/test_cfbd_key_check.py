"""Tests for the CFBD key check, which calls ``/info`` once."""

import httpx
import pytest

from core.services import runtime_settings, secret_settings
from stats.models import ApiCallLog
from stats.services import cfbd_key_check
from stats.services.cfbd_client import build_client
from stats.services.cfbd_errors import CfbdNotConfiguredError, CfbdRequestError

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("body", "tier", "remaining"),
    [
        ({"patronLevel": 0, "remainingCalls": 940}, "Free", 940),
        ({"patronLevel": 2, "remainingCalls": 30000}, "Patreon tier 2", 30000),
        ({"patronLevel": None}, "Free", None),
        ([], "Free", None),
    ],
)
def test_parse_info(body: object, tier: str, remaining: int | None) -> None:
    """The tier and remaining calls are read defensively from the body."""
    result = cfbd_key_check.parse_info(body)  # ty: ignore[invalid-argument-type]  # deliberately odd bodies
    assert (result.tier, result.remaining_calls) == (tier, remaining)


def test_check_key_without_a_key_raises() -> None:
    """No key means no request."""
    runtime_settings.invalidate_cache()
    with pytest.raises(CfbdNotConfiguredError):
        cfbd_key_check.check_key()


def test_check_key_calls_info_once_without_retrying(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing check sends one request and logs one call."""
    secret_settings.set_secret("CFBD_API_KEY", "test-key-0123456789")
    runtime_settings.invalidate_cache()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        """Answer every request with a server error."""
        seen.append(request)
        return httpx.Response(500)

    original = build_client

    def build(**kwargs: object) -> object:
        """Build the real client on the mock transport."""
        return original(
            transport=httpx.MockTransport(handler),
            sleep=lambda _: None,
            **kwargs,  # ty: ignore[invalid-argument-type]  # forwarded to build_client
        )

    monkeypatch.setattr(cfbd_key_check, "build_client", build)
    with pytest.raises(CfbdRequestError):
        cfbd_key_check.check_key()
    assert [r.url.path for r in seen] == ["/info"]
    assert ApiCallLog.objects.count() == 1
