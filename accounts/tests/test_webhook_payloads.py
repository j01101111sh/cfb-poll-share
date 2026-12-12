"""Tests for the payload each webhook provider receives."""

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime

from accounts.models import WebhookProvider
from accounts.services.webhook_payloads import SIGNATURE_HEADER, Message, build

MESSAGE = Message(
    event="sync_failed",
    title="Sync failed",
    body="Look at <ops> & more",
    url="https://cfb.example.com/ops/",
    site_name="Poll Share",
    sent_at=datetime(2031, 9, 6, 12, 0, tzinfo=UTC),
)


def test_discord_gets_content_and_no_mentions() -> None:
    """Discord content is bold title, body and link, with pings disabled."""
    prepared = build(WebhookProvider.DISCORD, MESSAGE, "")
    payload = json.loads(prepared.content)
    assert payload["content"].startswith("**Sync failed**")
    assert "https://cfb.example.com/ops/" in payload["content"]
    assert payload["allowed_mentions"] == {"parse": []}
    assert payload["username"] == "Poll Share"
    assert prepared.headers["Content-Type"] == "application/json"


def test_slack_escapes_markup() -> None:
    """Slack's three special characters are escaped in the text."""
    payload = json.loads(build(WebhookProvider.SLACK, MESSAGE, "").content)
    assert "&lt;ops&gt; &amp; more" in payload["text"]
    assert "<https://cfb.example.com/ops/|Open>" in payload["text"]


def test_ntfy_uses_headers_and_a_plain_body() -> None:
    """The title travels as an RFC 2047 word so any character survives."""
    message = Message(
        event="sync_failed",
        title="Café down",
        body="Body text",
        url=MESSAGE.url,
        site_name="Poll Share",
        sent_at=MESSAGE.sent_at,
    )
    prepared = build(WebhookProvider.NTFY, message, "tk_secret")
    assert prepared.content == b"Body text"
    title = prepared.headers["Title"]
    assert title.startswith("=?UTF-8?B?")
    encoded = title.removeprefix("=?UTF-8?B?").removesuffix("?=")
    assert base64.b64decode(encoded).decode() == "Café down"
    assert prepared.headers["Click"] == MESSAGE.url
    assert prepared.headers["Authorization"] == "Bearer tk_secret"


def test_ntfy_without_secret_or_link_sends_neither_header() -> None:
    """Optional headers are left out."""
    message = Message(
        event="x", title="T", body="", url="", site_name="S", sent_at=MESSAGE.sent_at
    )
    prepared = build(WebhookProvider.NTFY, message, "")
    assert prepared.content == b"T"
    assert "Click" not in prepared.headers
    assert "Authorization" not in prepared.headers


def test_generic_json_is_signed_when_there_is_a_secret() -> None:
    """The signature is an HMAC-SHA256 of the exact bytes sent."""
    prepared = build(WebhookProvider.GENERIC, MESSAGE, "s3cret")
    expected = hmac.new(b"s3cret", prepared.content, hashlib.sha256).hexdigest()
    assert prepared.headers[SIGNATURE_HEADER] == f"sha256={expected}"
    payload = json.loads(prepared.content)
    assert payload["event"] == "sync_failed"
    assert payload["sent_at"] == "2031-09-06T12:00:00+00:00"


def test_generic_json_is_unsigned_without_a_secret() -> None:
    """No secret, no signature header."""
    prepared = build(WebhookProvider.GENERIC, MESSAGE, "")
    assert SIGNATURE_HEADER not in prepared.headers


def test_long_text_is_clipped() -> None:
    """A message never exceeds the shared length limit."""
    long = Message(
        event="x",
        title="T",
        body="x" * 5000,
        url="",
        site_name="S",
        sent_at=MESSAGE.sent_at,
    )
    payload = json.loads(build(WebhookProvider.DISCORD, long, "").content)
    assert len(payload["content"]) <= 1900
