"""Check that a webhook URL points somewhere this server may send to (SSRF guard).

A staff member types the URL, but a mistake or a compromised account must not
let the server be aimed at its own network. The host is resolved and every
address it resolves to is checked. Private and loopback addresses are refused
unless staff allowed them for that endpoint; link-local (cloud metadata),
unspecified and multicast addresses are always refused. The caller sends to the
checked address, not the name, so a DNS answer that changes between the check
and the send cannot slip through.
"""

import ipaddress
import logging
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class UnsafeTargetError(Exception):
    """Raised for a URL that must not be used, with a message safe to show."""


@dataclass(frozen=True, slots=True)
class Target:
    """A URL that passed the checks, with the address to connect to."""

    scheme: str
    host: str
    port: int
    path_and_query: str
    address: str


def resolve(host: str, port: int) -> list[str]:
    """Return the distinct addresses ``host`` resolves to (a seam for tests)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return []
    found: list[str] = []
    for info in infos:
        address = str(info[4][0])
        if address not in found:
            found.append(address)
    return found


def _normalize(address: str) -> IPAddress:
    """Parse ``address``, unwrapping an IPv4-mapped IPv6 address."""
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _refusal(ip: IPAddress, *, allow_private: bool) -> str:
    """Return why ``ip`` may not be used, or an empty string if it may."""
    if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        return "points to a link-local, unspecified or multicast address"
    if not ip.is_global and not allow_private:
        return (
            "points to a private or loopback address; "
            "allow private targets for a self-hosted service"
        )
    return ""


def check_target(url: str, *, allow_private: bool) -> Target:
    """Validate ``url`` and return the address to send to.

    Raises:
        UnsafeTargetError: If the URL is malformed, uses a forbidden scheme,
            carries credentials, does not resolve, or resolves to a refused
            address.
    """
    parts = urlsplit(url.strip())
    hostname = parts.hostname
    if parts.scheme not in {"http", "https"} or hostname is None or hostname == "":
        raise UnsafeTargetError("Enter a full http or https URL.")
    if parts.scheme == "http" and not allow_private:
        raise UnsafeTargetError("Use an https URL, or allow private targets.")
    if parts.username is not None or parts.password is not None:
        raise UnsafeTargetError("Do not put a password in the URL; use the secret.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise UnsafeTargetError("The port in the URL is not valid.") from None
    addresses = resolve(hostname, port)
    if not addresses:
        raise UnsafeTargetError("The host name could not be resolved.")
    for address in addresses:
        reason = _refusal(_normalize(address), allow_private=allow_private)
        if reason:
            raise UnsafeTargetError(f"The URL {reason}.")
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    return Target(
        scheme=parts.scheme,
        host=hostname,
        port=port,
        path_and_query=path,
        address=addresses[0],
    )
