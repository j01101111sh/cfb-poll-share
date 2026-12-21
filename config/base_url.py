"""Derive host, CSRF and proxy settings from ``APP_BASE_URL``.

``APP_BASE_URL`` is the one address people use to reach the site, such as
``http://192.168.1.20:8000`` or ``https://cfb.example.ts.net``. Every setting
that depends on where the site lives follows from it, so moving from a LAN to
a reverse proxy changes one variable. See docs/base-url.md.
"""

import ipaddress
import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import SplitResult, urlsplit

from django.core.exceptions import ImproperlyConfigured

BASE_URL_SCHEMES: frozenset[str] = frozenset({"http", "https"})
DEFAULT_BASE_URL = "http://localhost:8000"

# The image's HEALTHCHECK requests http://127.0.0.1:8000/healthz. The health
# middleware answers that before host validation, but listing the host keeps
# any other local request from the container itself working too.
HEALTH_CHECK_HOST = "127.0.0.1"

# The header Caddy, nginx and Traefik set to the scheme the browser used.
PROXY_SSL_HEADER: tuple[str, str] = ("HTTP_X_FORWARDED_PROTO", "https")

_DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}
# The characters Django's own host validation accepts in a host name.
_HOST_NAME_RE = re.compile(r"^[a-z0-9.-]+$")


@dataclass(frozen=True, slots=True, kw_only=True)
class SiteSecurity:
    """The Django settings that follow from the base URL."""

    allowed_hosts: list[str]
    csrf_trusted_origins: list[str]
    secure_proxy_ssl_header: tuple[str, str] | None
    session_cookie_secure: bool
    csrf_cookie_secure: bool
    secure_hsts_seconds: int


def normalise_host(hostname: str) -> str:
    """Return ``hostname`` as Django compares it, or raise if it is not valid.

    Names are lower-cased and lose a trailing dot; IPv6 addresses are wrapped in
    brackets, which is how both ``ALLOWED_HOSTS`` and origins spell them.

    Raises:
        ValueError: If ``hostname`` is empty, a wildcard or holds other characters.
    """
    host = hostname.strip().lower().removesuffix(".")
    if ":" in host:
        try:
            return f"[{ipaddress.IPv6Address(host.strip('[]'))}]"
        except ValueError:
            raise ValueError(f"{hostname!r} is not a valid IPv6 address") from None
    if not host or not _HOST_NAME_RE.fullmatch(host) or ".." in host:
        raise ValueError(
            f"{hostname!r} is not a valid host name (letters, digits, dots and "
            "hyphens only; wildcards are not supported)"
        )
    return host


_DEV_SERVER_PORT = 8000
"""Port ``runserver`` listens on in development (Procfile.dev, compose.dev)."""


def _origin(scheme: str, host: str, port: int | None) -> str:
    """Return the origin a browser sends for ``scheme://host:port``.

    Browsers leave the default port out of the ``Origin`` header, and Django
    compares trusted origins as exact strings, so it is left out here too.
    """
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def _split(raw: str) -> tuple[SplitResult, int | None]:
    """Split ``raw`` into URL parts and its port, raising on a malformed port.

    Raises:
        ValueError: If the port is not a number from 0 to 65535.
    """
    parts = urlsplit(raw)
    try:
        port = parts.port
    except ValueError:
        raise ValueError("the port must be a number from 0 to 65535") from None
    return parts, port


def parse_base_url(raw: str) -> tuple[str, str, int | None]:
    """Validate a base URL and return its scheme, normalised host and port.

    Raises:
        ValueError: With a readable reason when the URL cannot be the site root.
    """
    parts, port = _split(raw.strip())
    if parts.scheme not in BASE_URL_SCHEMES:
        raise ValueError("it must start with http:// or https://")
    if parts.hostname is None or parts.hostname == "":
        raise ValueError("it must name a host, as in http://192.168.1.20:8000")
    if parts.username is not None or parts.password is not None:
        raise ValueError("it must not contain a user name or password")
    if parts.path not in ("", "/"):
        raise ValueError(
            f"it must not include a path (got {parts.path!r}); hosting under a "
            "sub-path is not supported, so serve the site at the root of its "
            "own host name"
        )
    if parts.query or parts.fragment:
        raise ValueError("it must not include a query string or fragment")
    return parts.scheme, normalise_host(parts.hostname), port


def parse_extra_host(raw: str) -> tuple[str, int | None]:
    """Validate one ``EXTRA_ALLOWED_HOSTS`` entry, ``host`` or ``host:port``.

    Raises:
        ValueError: With a readable reason when the entry is not a bare host.
    """
    entry = raw.strip()
    if "://" in entry or "/" in entry or "@" in entry:
        raise ValueError(
            f"{entry!r} must be a host name or IP address with an optional "
            "port, such as cfb.local or 192.168.1.20:8000, not a URL"
        )
    parts, port = _split(f"//{entry}")
    if parts.hostname is None or parts.hostname == "":
        raise ValueError(f"{entry!r} does not name a host")
    return normalise_host(parts.hostname), port


def derive_site_security(
    base_url: str,
    *,
    extra_hosts: Sequence[str] = (),
    trust_proxy_headers: bool = True,
    hsts_seconds: int = 0,
) -> SiteSecurity:
    """Work out the host, CSRF, cookie and proxy settings for ``base_url``.

    Args:
        base_url: ``APP_BASE_URL``, the address people use to reach the site.
        extra_hosts: ``EXTRA_ALLOWED_HOSTS``. Each entry also becomes a trusted
            origin with the base URL's scheme. An entry without a port takes the
            base URL's port, since it names the same server.
        trust_proxy_headers: ``TRUST_PROXY_HEADERS``. With an https base URL,
            trust ``X-Forwarded-Proto`` from the reverse proxy. Turn it off when
            the app terminates TLS itself, because only a proxy that overwrites
            the header makes it safe.
        hsts_seconds: ``SECURE_HSTS_SECONDS``. 0 leaves HSTS off.

    Raises:
        ImproperlyConfigured: Naming the variable and the reason it is invalid.
    """
    try:
        scheme, base_host, base_port = parse_base_url(base_url)
    except ValueError as exc:
        raise ImproperlyConfigured(
            f"APP_BASE_URL is invalid: {exc} (got {base_url!r})"
        ) from None

    hosts: list[str] = [base_host]
    origins: list[str] = [_origin(scheme, base_host, base_port)]
    for entry in extra_hosts:
        try:
            host, port = parse_extra_host(entry)
        except ValueError as exc:
            raise ImproperlyConfigured(
                f"EXTRA_ALLOWED_HOSTS is invalid: {exc}"
            ) from None
        hosts.append(host)
        origins.append(_origin(scheme, host, base_port if port is None else port))
    hosts.append(HEALTH_CHECK_HOST)

    if hsts_seconds < 0:
        raise ImproperlyConfigured("SECURE_HSTS_SECONDS must not be negative")
    secure = scheme == "https"
    if hsts_seconds and not secure:
        raise ImproperlyConfigured(
            "SECURE_HSTS_SECONDS is set but APP_BASE_URL uses http; HSTS only "
            "applies to an https site, so leave it unset or use an https URL"
        )

    return SiteSecurity(
        # dict.fromkeys drops repeats and keeps the first-seen order.
        allowed_hosts=list(dict.fromkeys(hosts)),
        csrf_trusted_origins=list(dict.fromkeys(origins)),
        secure_proxy_ssl_header=PROXY_SSL_HEADER
        if secure and trust_proxy_headers
        else None,
        session_cookie_secure=secure,
        csrf_cookie_secure=secure,
        secure_hsts_seconds=hsts_seconds if secure else 0,
    )


def dev_trusted_origins(origins: Sequence[str], base_url: str) -> list[str]:
    """Extend ``origins`` with the extra origins a dev server is reached by.

    Development only; never call this from prod settings. Port forwarding (a
    Codespace, a dev container, an SSH tunnel) often hands Django a request that
    names ``localhost`` while the browser address is something else, with either
    scheme, so the CSRF origin check would reject every POST. This trusts the
    local names over http and https on the base URL's port and on the dev
    server's own port, 8000. The second matters in a Codespace, where
    ``APP_BASE_URL`` is the forwarded https address (port 443) but the editor's
    forwarded port reaches the app as ``http://localhost:8000``. The forwarded
    address stays trusted as well.

    Args:
        origins: The origins already derived from ``APP_BASE_URL``.
        base_url: ``APP_BASE_URL``; only its port is used (plus 8000).

    Raises:
        ImproperlyConfigured: If ``base_url`` is invalid.
    """
    try:
        _scheme, _host, port = parse_base_url(base_url)
    except ValueError as exc:
        raise ImproperlyConfigured(
            f"APP_BASE_URL is invalid: {exc} (got {base_url!r})"
        ) from None
    extra = [
        _origin(scheme, host, dev_port)
        for host in ("localhost", "127.0.0.1", "[::1]")
        for scheme in ("http", "https")
        for dev_port in dict.fromkeys([port, _DEV_SERVER_PORT])
    ]
    return list(dict.fromkeys([*origins, *extra]))
