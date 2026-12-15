"""Tests for the base layout every page extends."""

import re

import pytest
from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import Client, RequestFactory
from pytest_django.fixtures import Settings

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash

pytestmark = [pytest.mark.usefixtures("recorded_manifest"), pytest.mark.django_db]

# Classes that give an element the 44x44 px minimum tap size.
TAP_CLASSES = ("btn", "btn-icon", "min-h-tap")


@pytest.fixture
def ui_kit_html(client: Client) -> str:
    """Render the UI kit, which uses the base layout and every partial."""
    staff = UserFactory.create(staff=True)
    client.login(username=staff.username, password=DEFAULT_PASSWORD)
    response = client.get("/ui-kit/")
    assert response.status_code == 200
    return squash(response.content.decode())


def render_base(rf: RequestFactory) -> str:
    """Render ``base.html`` alone for an anonymous request."""
    request = rf.get("/")
    request.user = AnonymousUser()
    return squash(render_to_string("base.html", request=request))


@pytest.mark.django_db
def test_base_has_landmarks_and_skip_link(ui_kit_html: str) -> None:
    """Header, navigation, main and footer landmarks exist, with a skip link first."""
    body = ui_kit_html.split("<body", 1)[1]
    first_link = re.search(r"<a [^>]*>", body)
    assert first_link is not None
    assert 'href="#main"' in first_link.group(0)
    assert "focus:not-sr-only" in first_link.group(0)
    assert '<main id="main" tabindex="-1"' in ui_kit_html
    assert "<header" in ui_kit_html
    assert "<footer" in ui_kit_html
    assert '<nav aria-label="Primary"' in ui_kit_html


@pytest.mark.django_db
def test_base_head_is_mobile_ready(ui_kit_html: str) -> None:
    """The page declares its language, charset, description and viewport."""
    assert '<html lang="en">' in ui_kit_html
    assert '<meta charset="utf-8" />' in ui_kit_html
    assert (
        '<meta name="viewport" content="width=device-width, initial-scale=1" />'
        in ui_kit_html
    )
    assert '<meta name="description" content="' in ui_kit_html


@pytest.mark.django_db
def test_base_has_no_inline_script_or_style(ui_kit_html: str) -> None:
    """Nothing in the layout needs the CSP nonce: no inline code or styles."""
    scripts = re.findall(
        r"<script\b([^>]*)>(.*?)</script[^>]*>", ui_kit_html, flags=re.S | re.I
    )
    assert scripts
    assert all('src="' in attrs and body == "" for attrs, body in scripts)
    assert "<style" not in ui_kit_html
    assert " style=" not in ui_kit_html
    assert re.search(r"\son[a-z]+=", ui_kit_html) is None


@pytest.mark.django_db
def test_interactive_targets_have_tap_size(ui_kit_html: str) -> None:
    """Every link and button carries a class that makes it at least 44x44 px.

    The skip link gets its size from ``focus:min-h-tap`` once it is shown.
    """
    body = ui_kit_html.split("<body", 1)[1]
    for tag in re.findall(r"<(?:a|button)\b[^>]*>", body):
        match = re.search(r'class="([^"]*)"', tag)
        assert match is not None, tag
        classes = match.group(1).split()
        assert any(c in TAP_CLASSES or c == "focus:min-h-tap" for c in classes), tag


@pytest.mark.django_db
def test_mobile_menu_opens_the_nav_drawer(ui_kit_html: str) -> None:
    """The menu button shows only on small screens and targets the nav drawer."""
    assert re.search(
        r'<button type="button" class="btn-icon -ml-2 md:hidden" '
        r'popovertarget="nav-drawer" aria-label="Open menu">',
        ui_kit_html,
    )
    assert '<div id="nav-drawer" popover role="dialog"' in ui_kit_html
    assert 'aria-current="page">UI kit</a>' in ui_kit_html


def test_base_title_and_header_use_site_name(
    rf: RequestFactory, settings: Settings
) -> None:
    """The title and header show ``SITE_NAME``."""
    settings.SITE_NAME = "Saturday Numbers"
    html = render_base(rf)
    assert "<title>Saturday Numbers</title>" in html
    assert ">Saturday Numbers</a>" in html


def test_base_menu_links_every_section(rf: RequestFactory) -> None:
    """Leaderboards, Rankings and Predictions are all linked."""
    html = render_base(rf)
    assert 'href="/rankings/"' in html
    assert 'href="/leaderboards/"' in html
    assert 'href="/predictions/"' in html


@pytest.mark.django_db
def test_anonymous_header_offers_sign_in_and_no_account_drawer(
    rf: RequestFactory,
) -> None:
    """Signed-out visitors get a sign-in link, not the account menu."""
    html = render_base(rf)
    assert 'href="/accounts/login/"' in html
    assert 'id="account-drawer"' not in html


@pytest.mark.django_db
def test_signed_in_header_has_account_drawer_with_post_sign_out(
    client: Client,
) -> None:
    """Signed-in pages get an account button, a drawer and a POST sign-out form."""
    user = UserFactory.create(display_name="Casey")
    client.force_login(user)
    html = squash(client.get("/accounts/password/change/").content.decode())
    assert 'popovertarget="account-drawer"' in html
    assert 'id="account-drawer"' in html
    assert 'action="/accounts/logout/"' in html
    assert "Change password" in html
    assert "Casey" in html


@pytest.mark.django_db
def test_sign_in_link_is_hidden_on_the_sign_in_page(client: Client) -> None:
    """The login page does not link to itself in the header."""
    html = squash(client.get("/accounts/login/").content.decode())
    header = html.split("</header>")[0]
    assert "Sign in</a>" not in header


def test_drawer_close_button_takes_focus_when_it_opens(rf: RequestFactory) -> None:
    """The drawer's close button is autofocus, so a screen reader lands inside it."""
    html = render_base(rf)
    drawer = re.search(r'<div id="nav-drawer".*?aria-label="Close menu"', html)
    assert drawer is not None
    assert "autofocus" in drawer.group(0)


def test_header_grows_instead_of_clipping_at_large_text(rf: RequestFactory) -> None:
    """The header has a minimum height and wraps, so 200 percent text is not cut off."""
    html = render_base(rf)
    header = re.search(r"<header.*?<div class=\"([^\"]*)\"", html)
    assert header is not None
    classes = header.group(1).split()
    assert "min-h-16" in classes
    assert "flex-wrap" in classes
    assert "h-16" not in classes


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("kind", "expected"),
    [("staff", True), ("regular", False), ("anonymous", False)],
)
def test_operations_link_is_for_staff_only(
    client: Client, kind: str, expected: bool
) -> None:
    """Only staff see the Operations link to ``/ops/`` in the account menu."""
    if kind == "staff":
        client.force_login(UserFactory.create(staff=True))
    elif kind == "regular":
        client.force_login(UserFactory.create())
    html = squash(client.get("/ui-kit/").content.decode())
    assert ('href="/ops/"' in html) is expected


def test_base_help_link_points_at_docs_url_in_footer_and_drawer(
    rf: RequestFactory, settings: Settings
) -> None:
    """The Help link shows in the footer and the nav drawer with ``DOCS_URL``."""
    settings.DOCS_URL = "https://docs.example.test/"
    html = render_base(rf)
    assert html.count("data-help-link") == 2
    assert 'href="https://docs.example.test/"' in html


def test_base_help_link_hidden_when_docs_url_empty(
    rf: RequestFactory, settings: Settings
) -> None:
    """An empty ``DOCS_URL`` removes the Help link."""
    settings.DOCS_URL = ""
    assert "data-help-link" not in render_base(rf)
