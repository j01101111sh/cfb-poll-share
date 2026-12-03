"""Mask secrets in text before it reaches a log line.

Two complementary rules apply:

* **Known values.** Secret environment variables (``secret=True`` in
  ``config.env``) and any value passed to ``register_secret`` are replaced
  wherever they appear. The CFBD client registers its key this way.
* **Patterns.** Bearer secrets that are generated per user, such as invite and
  setup tokens, cannot be known in advance, so they are masked by where they
  appear: in ``/invite/<token>/`` and ``/setup/<token>/`` paths, in
  ``Authorization`` headers, in URL passwords and after names like ``token=``,
  ``api_key:`` or ``"password": ``.
"""

import re
import threading
from collections.abc import Iterable

REDACTED = "[REDACTED]"

# Shorter values are too likely to be ordinary words or numbers to mask safely.
MIN_SECRET_LENGTH = 8

# Names (of fields, parameters or headers) whose values are secret.
_SENSITIVE_NAME = (
    r"[\w-]*(?:token|secret|password|passwd|api[_-]?key|access[_-]?key)[\w-]*"
)

# Characters that end a secret value: whitespace, quotes and URL or list separators.
_VALUE = r"[^\s\"'&,;<>()\[\]{}]+"

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Invite and setup links carry the token as the next path segment.
    (
        re.compile(r"(/(?:invite|setup)/)[^/?#\s\"'<>]+", re.IGNORECASE),
        rf"\1{REDACTED}",
    ),
    # HTTP authorization schemes, e.g. "Authorization: Bearer <key>".
    (re.compile(r"\b(Bearer|Basic|Token)\s+[A-Za-z0-9._~+/=-]+"), rf"\1 {REDACTED}"),
    # The password in a URL's user info, e.g. postgres://user:<password>@host.
    (re.compile(r"(://[^:/@\s]*:)[^@/\s]+@"), rf"\1{REDACTED}@"),
    # name=value, name: value, 'name': 'value' and "name": "value" pairs whose
    # name mentions a token, secret, password or API key.
    (
        re.compile(
            rf"(\b{_SENSITIVE_NAME}[\"']?\s*[:=]\s*[\"']?){_VALUE}",
            re.IGNORECASE,
        ),
        rf"\1{REDACTED}",
    ),
)

_SENSITIVE_NAME_RE = re.compile(_SENSITIVE_NAME, re.IGNORECASE)

_lock = threading.Lock()
_known_secrets: set[str] = set()


def register_secret(value: str) -> None:
    """Mask ``value`` in every later log line.

    Values shorter than ``MIN_SECRET_LENGTH`` are ignored, because masking
    them would hide ordinary text.
    """
    if len(value) >= MIN_SECRET_LENGTH:
        with _lock:
            _known_secrets.add(value)


def register_secrets(values: Iterable[str]) -> None:
    """Call ``register_secret`` for each of ``values``."""
    for value in values:
        register_secret(value)


def is_secret_name(name: str) -> bool:
    """Return whether ``name`` names a secret, such as ``invite_token``."""
    return _SENSITIVE_NAME_RE.fullmatch(name) is not None


def redact(text: str) -> str:
    """Return ``text`` with known secret values and secret-shaped parts masked."""
    with _lock:
        # Longest first, so a secret that contains another is masked whole.
        known = sorted(_known_secrets, key=len, reverse=True)
    for value in known:
        text = text.replace(value, REDACTED)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
