"""The Content Security Policy every page is served with.

Django's ``ContentSecurityPolicyMiddleware`` renders these dictionaries into
the ``Content-Security-Policy`` (or ``-Report-Only``) header. ``CSP.NONCE`` is
replaced with a fresh per-request nonce, which templates read through the
``csp`` context processor (``{{ csp_nonce }}`` or ``{% csp_nonce_attr %}``).

Every script, stylesheet, image and font is a file served from this site, so
nothing here names a third-party host. The frontend build refuses output that
would need ``'unsafe-inline'``, ``'unsafe-eval'`` or ``data:`` (ADR 0001).
"""

from django.utils.csp import CSP

type Policy = dict[str, list[str]]


def content_security_policy() -> Policy:
    """Return a fresh copy of the site's Content Security Policy."""
    return {
        "default-src": [CSP.SELF],
        "script-src": [CSP.SELF, CSP.NONCE],
        "style-src": [CSP.SELF, CSP.NONCE],
        # Team logos are cached to local storage (E5-04), never hot-linked.
        "img-src": [CSP.SELF],
        "font-src": [CSP.SELF],
        "connect-src": [CSP.SELF],
        "object-src": [CSP.NONE],
        # No page uses <base>, so an injected one cannot redirect relative URLs.
        "base-uri": [CSP.NONE],
        "form-action": [CSP.SELF],
        "frame-ancestors": [CSP.NONE],
    }


def csp_settings(*, report_only: bool) -> tuple[Policy, Policy]:
    """Return ``(SECURE_CSP, SECURE_CSP_REPORT_ONLY)``.

    Exactly one of the two holds the policy. Report-only mode lets the browser
    log violations to its console without blocking anything, for
    troubleshooting a page the enforced policy breaks.

    Args:
        report_only: Send the policy as ``Content-Security-Policy-Report-Only``.
    """
    if report_only:
        return {}, content_security_policy()
    return content_security_policy(), {}
