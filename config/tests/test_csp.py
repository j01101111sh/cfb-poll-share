"""Tests for the Content Security Policy and the settings that switch it on."""

import os
import re
import subprocess  # nosec B404  # runs only this repo's own interpreter
import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client
from django.test.utils import override_settings
from django.utils.csp import CSP

from config.csp import content_security_policy, csp_settings
from config.env import env
from core.health_paths import HEALTHZ_PATH

BASE_DIR = Path(settings.BASE_DIR)
# A page every install serves as HTML, and whose template uses the nonce.
HTML_PAGE = "/admin/login/"
NONCE_IN_HEADER = re.compile(r"'nonce-([^']+)'")
NONCE_IN_HTML = re.compile(r'nonce="([^"]+)"')


def _directives(header: str) -> dict[str, list[str]]:
    """Split a CSP header value into ``{directive: [sources]}``."""
    parsed: dict[str, list[str]] = {}
    for part in header.split(";"):
        name, *sources = part.split()
        parsed[name] = sources
    return parsed


def _load_csp_settings(report_only: str) -> subprocess.CompletedProcess[str]:
    """Load the test settings in a fresh interpreter with ``CSP_REPORT_ONLY`` set.

    A subprocess is needed because the variable is read once, at import time.
    """
    child_env = {
        **os.environ,
        "CSP_REPORT_ONLY": report_only,
        "DJANGO_SETTINGS_MODULE": "config.settings.test",
    }
    return subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [
            sys.executable,
            "-c",
            "import django; from django.conf import settings; django.setup(); "
            "print('ENFORCE', bool(settings.SECURE_CSP)); "
            "print('REPORT_ONLY', bool(settings.SECURE_CSP_REPORT_ONLY))",
        ],
        cwd=BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_policy_has_the_required_directives() -> None:
    """The policy starts from 'self' and shuts off plugins and framing."""
    policy = content_security_policy()
    assert policy["default-src"] == [CSP.SELF]
    assert policy["script-src"] == [CSP.SELF, CSP.NONCE]
    assert policy["object-src"] == [CSP.NONE]
    assert policy["frame-ancestors"] == [CSP.NONE]


def test_policy_names_no_third_party_host() -> None:
    """Every source is a keyword or the nonce, so nothing loads from elsewhere."""
    allowed = {CSP.SELF, CSP.NONE, CSP.NONCE}
    for directive, sources in content_security_policy().items():
        assert set(sources) <= allowed, directive


def test_policy_never_allows_unsafe_sources() -> None:
    """No directive weakens the policy with an unsafe keyword or a scheme source."""
    sources = {s for values in content_security_policy().values() for s in values}
    assert not sources & {CSP.UNSAFE_INLINE, CSP.UNSAFE_EVAL, CSP.UNSAFE_HASHES}
    assert not {s for s in sources if s.endswith(":")}


def test_policy_is_a_fresh_copy() -> None:
    """Changing one copy, as a view override might, leaves the next one alone."""
    first = content_security_policy()
    first["img-src"].append("https://example.com")
    assert content_security_policy()["img-src"] == [CSP.SELF]


def test_csp_settings_enforce_by_default() -> None:
    """Without report-only mode, the policy is enforced and nothing is reported."""
    enforce, report_only = csp_settings(report_only=False)
    assert enforce == content_security_policy()
    assert report_only == {}


def test_csp_settings_report_only_mode() -> None:
    """Report-only mode moves the whole policy to the report-only header."""
    enforce, report_only = csp_settings(report_only=True)
    assert enforce == {}
    assert report_only == content_security_policy()


def test_settings_enforce_the_policy() -> None:
    """The running settings enforce the policy and send no report-only header."""
    assert content_security_policy() == settings.SECURE_CSP
    assert settings.SECURE_CSP_REPORT_ONLY == {}


def test_csp_report_only_is_registered() -> None:
    """The switch is a documented boolean that is off by default."""
    var = next(v for v in env.variables if v.name == "CSP_REPORT_ONLY")
    assert var.type_name == "bool"
    assert var.default is False


@pytest.mark.parametrize(
    ("raw", "enforce", "report_only"),
    [("true", False, True), ("false", True, False)],
)
def test_csp_report_only_variable_switches_header(
    raw: str, enforce: bool, report_only: bool
) -> None:
    """``CSP_REPORT_ONLY`` picks which of the two settings holds the policy."""
    result = _load_csp_settings(raw)
    assert result.returncode == 0, result.stderr
    assert f"ENFORCE {enforce}" in result.stdout
    assert f"REPORT_ONLY {report_only}" in result.stdout


def test_middleware_runs_right_after_whitenoise() -> None:
    """Static files answer before the CSP middleware; every page gets the header."""
    whitenoise = settings.MIDDLEWARE.index("whitenoise.middleware.WhiteNoiseMiddleware")
    assert (
        settings.MIDDLEWARE[whitenoise + 1]
        == "django.middleware.csp.ContentSecurityPolicyMiddleware"
    )


def test_templates_get_the_nonce() -> None:
    """The ``csp`` context processor is on, so templates can read the nonce."""
    processors = settings.TEMPLATES[0]["OPTIONS"]["context_processors"]
    assert "django.template.context_processors.csp" in processors


@pytest.mark.django_db
def test_html_response_carries_the_enforced_policy(client: Client) -> None:
    """An HTML page is served with the full policy and no report-only header."""
    response = client.get(HTML_PAGE)
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/html")
    assert CSP.HEADER_REPORT_ONLY not in response
    directives = _directives(response[CSP.HEADER_ENFORCE])
    assert directives["default-src"] == ["'self'"]
    assert directives["object-src"] == ["'none'"]
    assert directives["frame-ancestors"] == ["'none'"]
    assert directives["script-src"][0] == "'self'"
    assert NONCE_IN_HEADER.fullmatch(directives["script-src"][1])


@pytest.mark.django_db
def test_page_nonce_matches_the_header(client: Client) -> None:
    """Elements the template marks with a nonce carry the header's nonce."""
    response = client.get(HTML_PAGE)
    header_nonce = NONCE_IN_HEADER.search(response[CSP.HEADER_ENFORCE])
    assert header_nonce is not None
    page_nonces = set(NONCE_IN_HTML.findall(response.content.decode()))
    assert page_nonces == {header_nonce.group(1)}


@pytest.mark.django_db
def test_each_response_gets_a_new_nonce(client: Client) -> None:
    """A nonce is never reused, so a leaked one is useless on the next page."""
    nonces = {
        NONCE_IN_HEADER.search(client.get(HTML_PAGE)[CSP.HEADER_ENFORCE])
        for _ in range(2)
    }
    values = {match.group(1) for match in nonces if match is not None}
    assert len(values) == 2


@pytest.mark.django_db
def test_not_found_page_carries_the_policy(client: Client) -> None:
    """Error pages are covered too, not only pages that render a template."""
    response = client.get("/no-such-page/")
    assert response.status_code == 404
    assert CSP.HEADER_ENFORCE in response


@pytest.mark.django_db
def test_report_only_mode_sends_only_the_report_only_header(client: Client) -> None:
    """In report-only mode the browser is told to report, never to block."""
    enforce, report_only = csp_settings(report_only=True)
    with override_settings(SECURE_CSP=enforce, SECURE_CSP_REPORT_ONLY=report_only):
        response = client.get(HTML_PAGE)
    assert CSP.HEADER_ENFORCE not in response
    directives = _directives(response[CSP.HEADER_REPORT_ONLY])
    assert directives["frame-ancestors"] == ["'none'"]


def test_health_probes_skip_the_policy(client: Client) -> None:
    """Probes answer before the CSP middleware runs; their JSON needs no policy."""
    response = client.get(HEALTHZ_PATH)
    assert response.status_code == 200
    assert CSP.HEADER_ENFORCE not in response
