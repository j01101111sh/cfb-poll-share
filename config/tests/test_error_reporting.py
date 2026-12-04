"""Tests for opt-in error reporting (E12-06)."""

from typing import Any
from unittest import mock

import pytest
from django.conf import settings

from config import error_reporting
from config.env import env
from core.log.redaction import REDACTED, register_secret


def test_dsn_is_registered_as_an_empty_secret() -> None:
    """``SENTRY_DSN`` defaults to empty and is masked in logs."""
    variable = next(v for v in env.variables if v.name == "SENTRY_DSN")
    assert variable.default == ""
    assert variable.secret is True


def test_nothing_starts_without_a_dsn() -> None:
    """With no DSN the SDK is never initialised, so nothing is sent."""
    with mock.patch.object(error_reporting.sentry_sdk, "init") as init:
        started = error_reporting.init_error_reporting("", release="1", environment="x")
    assert started is False
    init.assert_not_called()


def test_dsn_starts_the_sdk_with_privacy_options() -> None:
    """A DSN starts the SDK with PII, locals, bodies and traces switched off."""
    with mock.patch.object(error_reporting.sentry_sdk, "init") as init:
        started = error_reporting.init_error_reporting(
            "https://key@example.invalid/1", release="1.2.3", environment="production"
        )
    assert started is True
    kwargs = init.call_args.kwargs
    collection = kwargs["data_collection"]
    assert collection["user_info"] is False
    assert collection["stack_frame_variables"] is False
    assert collection["http_bodies"] == []
    assert collection["cookies"] == {"mode": "off"}
    assert kwargs["max_request_body_size"] == "never"
    assert kwargs["traces_sample_rate"] == 0.0
    assert kwargs["before_send"] is error_reporting.scrub_event
    assert kwargs["release"] == "1.2.3"


def test_scrub_event_drops_personal_data() -> None:
    """Request, user and host name never survive ``before_send``."""
    event: Any = {
        "message": "boom",
        "user": {"email": "a@example.com", "ip_address": "10.0.0.1"},
        "server_name": "joshs-laptop",
        "request": {"url": "/invite/abc", "cookies": {"sessionid": "s"}},
    }
    scrubbed = error_reporting.scrub_event(event, {})
    assert scrubbed == {"message": "boom"}


def test_scrub_event_masks_secrets_everywhere() -> None:
    """Known secrets and token patterns are masked in nested values."""
    key = "cfbd-key-0123456789"
    register_secret(key)
    event: Any = {
        "exception": {
            "values": [{"type": "Error", "value": f"401 for key {key}"}],
        },
        "extra": {"url": "https://x/setup/tok3n123/", "n": 3, "t": ("a", key)},
    }
    scrubbed = error_reporting.scrub_event(event, {})
    assert scrubbed is not None
    text = repr(scrubbed)
    assert key not in text
    assert "tok3n123" not in text
    assert REDACTED in text
    assert scrubbed["extra"]["n"] == 3
    assert isinstance(scrubbed["extra"]["t"], tuple)


def test_scrub_breadcrumb_masks_secrets() -> None:
    """Breadcrumbs are redacted too."""
    crumb = {"message": "password=hunter2hunter2"}
    assert "hunter2" not in repr(error_reporting.scrub_breadcrumb(crumb, {}))


def test_app_startup_leaves_reporting_off_by_default() -> None:
    """The test settings carry no DSN, so reporting is off."""
    assert settings.SENTRY_DSN == ""


def test_bad_dsn_is_reported_not_fatal(caplog: pytest.LogCaptureFixture) -> None:
    """A malformed DSN logs a warning and leaves reporting off."""
    started = error_reporting.init_error_reporting(
        "not-a-dsn", release="1", environment="x"
    )
    assert started is False
    assert "not a valid DSN" in caplog.text
