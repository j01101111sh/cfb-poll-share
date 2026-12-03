"""Work out the address a request really came from."""

from django.conf import settings
from django.http import HttpRequest

UNKNOWN_IP = "unknown"


def client_ip(request: HttpRequest) -> str:
    """Return the client address used to count failed attempts.

    With ``TRUSTED_PROXY_HOPS`` at 0 this is the connecting address. With N
    trusted proxies it is the Nth address from the right of
    ``X-Forwarded-For``, which is the last one a proxy we control wrote. Taking
    from the right ignores anything a client forged on the left.
    """
    remote = str(request.META.get("REMOTE_ADDR") or UNKNOWN_IP)
    hops = int(settings.TRUSTED_PROXY_HOPS)
    if hops <= 0:
        return remote
    forwarded = [
        part.strip()
        for part in str(request.headers.get("x-forwarded-for", "")).split(",")
        if part.strip()
    ]
    if len(forwarded) < hops:
        # Fewer hops than promised: the header is missing or the setting is
        # wrong, so fall back to the address we can trust.
        return remote
    return forwarded[-hops]
