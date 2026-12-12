"""Build the request body and headers for each webhook provider."""

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from accounts.models import WebhookProvider

# Discord allows 2000 characters of content, Slack more; stay under both.
MAX_TEXT: Final = 1900
SIGNATURE_HEADER: Final = "X-Signature-256"


@dataclass(frozen=True, slots=True)
class Message:
    """What to say. ``url`` is an absolute link or empty."""

    event: str
    title: str
    body: str
    url: str
    site_name: str
    sent_at: datetime


@dataclass(frozen=True, slots=True)
class Prepared:
    """A request body and its headers, ready to send."""

    content: bytes
    headers: dict[str, str]


def _clip(text: str) -> str:
    """Cut ``text`` to the shared length limit."""
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"


def _plain(message: Message) -> str:
    """Return the message as plain text lines."""
    lines = [message.title]
    if message.body:
        lines.append(message.body)
    if message.url:
        lines.append(message.url)
    return _clip("\n".join(lines))


def _slack_escape(text: str) -> str:
    """Escape the three characters Slack treats as markup."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _header_safe(text: str) -> str:
    """Encode ``text`` as an RFC 2047 word so any characters survive a header."""
    encoded = base64.b64encode(text.encode()).decode("ascii")
    return f"=?UTF-8?B?{encoded}?="


def _json(payload: dict[str, object]) -> bytes:
    """Serialize ``payload`` compactly and deterministically."""
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()


def build(provider: str, message: Message, secret: str) -> Prepared:
    """Return the request for ``provider``.

    ``secret`` signs the generic payload and is sent as a bearer token to ntfy;
    Discord and Slack carry their secret in the URL, so it is unused there.
    """
    json_headers = {"Content-Type": "application/json"}
    if provider == WebhookProvider.DISCORD:
        content = _clip(f"**{message.title}**\n{message.body}\n{message.url}".strip())
        # An empty parse list stops names like @everyone from pinging anyone.
        payload: dict[str, object] = {
            "username": message.site_name[:80],
            "content": content,
            "allowed_mentions": {"parse": []},
        }
        return Prepared(_json(payload), json_headers)
    if provider == WebhookProvider.SLACK:
        link = f"<{message.url}|Open>" if message.url else ""
        text = (
            f"*{_slack_escape(message.title)}*\n{_slack_escape(message.body)}\n{link}"
        )
        return Prepared(_json({"text": _clip(text.strip())}), json_headers)
    if provider == WebhookProvider.NTFY:
        headers = {"Title": _header_safe(message.title[:200]), "Priority": "default"}
        if message.url:
            headers["Click"] = message.url
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        text = _clip(message.body or message.title)
        return Prepared(text.encode(), headers)
    generic: dict[str, object] = {
        "event": message.event,
        "title": message.title,
        "body": message.body,
        "url": message.url,
        "site": message.site_name,
        "sent_at": message.sent_at.isoformat(),
    }
    content_bytes = _json(generic)
    headers = dict(json_headers)
    if secret:
        digest = hmac.new(secret.encode(), content_bytes, hashlib.sha256).hexdigest()
        headers[SIGNATURE_HEADER] = f"sha256={digest}"
    return Prepared(content_bytes, headers)
