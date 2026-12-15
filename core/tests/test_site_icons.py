"""Tests for the favicon set, the web app manifest and their links in the layout."""

import json
import struct
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from django.test import Client, RequestFactory
from pytest_django.fixtures import Settings

from accounts.tests.factories import UserFactory
from core.tests.support.layout import squash

pytestmark = [pytest.mark.usefixtures("recorded_manifest"), pytest.mark.django_db]

CALLERS: tuple[str, ...] = ("anonymous", "user", "staff")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def render_head(rf: RequestFactory) -> str:
    """Render ``base.html`` for an anonymous request and return the squashed HTML."""
    request = rf.get("/")
    request.user = AnonymousUser()
    return squash(render_to_string("base.html", request=request))


def png_size(path: str) -> tuple[int, int]:
    """Read the width and height from a PNG header."""
    header = Path(path).read_bytes()[:24]
    assert header.startswith(PNG_MAGIC)
    width, height = struct.unpack(">II", header[16:24])
    return width, height


def test_base_links_every_icon_with_static_urls(rf: RequestFactory) -> None:
    """The layout links the SVG and ICO icons, the touch icon and the manifest."""
    html = render_head(rf)
    assert 'rel="icon" href="/static/icons/icon.svg" type="image/svg+xml"' in html
    assert 'rel="icon" href="/static/icons/favicon.ico"' in html
    assert 'rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png"' in html
    assert 'rel="manifest" href="/site.webmanifest"' in html
    assert "data:" not in html.split("</head>", 1)[0]


def test_linked_static_icons_exist() -> None:
    """Every static file the layout and manifest point to is in the repo."""
    for name in (
        "icon.svg",
        "favicon.ico",
        "apple-touch-icon.png",
        "icon-192.png",
        "icon-512.png",
        "icon-maskable-512.png",
    ):
        assert finders.find(f"icons/{name}") is not None, name


def test_each_site_has_its_own_tile_colour() -> None:
    """Main is dark blue, the admin red and the docs light blue, in any theme."""
    main = Path(str(finders.find("icons/icon.svg"))).read_text()
    admin = Path(str(finders.find("icons/icon-admin.svg"))).read_text()
    docs = (Path(__file__).resolve().parents[2] / "docs/_static/icon.svg").read_text()
    assert ".tile { fill: #0b4c92; }" in main
    assert ".tile { fill: #b3261e; }" in admin
    assert ".tile { fill: #8ec5ff; }" in docs
    for svg in (main, admin, docs):
        assert "prefers-color-scheme" not in svg


def test_admin_pages_link_the_red_icon(client: Client) -> None:
    """The admin login page uses the red tab icon, not the main site's."""
    response = client.get(f"/{settings.ADMIN_URL_PATH}login/")
    assert b"/static/icons/icon-admin.svg" in response.content


def test_png_sizes_match_their_names() -> None:
    """The touch icon is 180 px and the manifest icons are 192 and 512 px."""
    sizes = {
        "apple-touch-icon.png": (180, 180),
        "icon-192.png": (192, 192),
        "icon-512.png": (512, 512),
        "icon-maskable-512.png": (512, 512),
    }
    for name, expected in sizes.items():
        assert png_size(str(finders.find(f"icons/{name}"))) == expected


@pytest.mark.parametrize("caller", CALLERS)
@pytest.mark.django_db
def test_favicon_is_served_from_the_root(caller: str) -> None:
    """``/favicon.ico`` returns 200 with an icon type for every kind of visitor."""
    client = Client()
    if caller != "anonymous":
        client.force_login(UserFactory.create(staff=caller == "staff"))
    response = client.get("/favicon.ico")
    assert response.status_code == 200
    assert response["Content-Type"] == "image/x-icon"
    assert response.content[:4] == b"\x00\x00\x01\x00"  # ICO header


def test_manifest_is_valid_json_with_site_name(
    client: Client, settings: Settings
) -> None:
    """The manifest takes its names from ``SITE_NAME`` and has the required keys."""
    settings.SITE_NAME = "Test Poll Site Long Name"
    response = client.get("/site.webmanifest")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/manifest+json"
    manifest = json.loads(response.content)
    assert manifest["name"] == "Test Poll Site Long Name"
    assert manifest["short_name"] == "Test Poll Si"
    assert manifest["start_url"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["theme_color"] == "#0b4c92"
    assert manifest["background_color"] == "#f9fafb"


def test_manifest_icons_resolve_with_one_maskable(client: Client) -> None:
    """Icons are 192 and 512 px PNGs that load, and one is maskable."""
    icons = json.loads(client.get("/site.webmanifest").content)["icons"]
    assert {icon["sizes"] for icon in icons} == {"192x192", "512x512"}
    assert [icon["purpose"] for icon in icons].count("maskable") == 1
    for icon in icons:
        assert icon["type"] == "image/png"
        name = icon["src"].lstrip("/").removeprefix(settings.STATIC_URL.lstrip("/"))
        assert finders.find(name) is not None, icon["src"]


def test_health_endpoints_unchanged(client: Client) -> None:
    """The probes still answer from the middleware."""
    assert client.get("/healthz").status_code == 200
