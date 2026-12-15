"""Tests for logo download, storage and the logo view."""

import io
import secrets
from pathlib import Path

import httpx
import pytest
from django.test import Client
from django.urls import reverse
from PIL import Image
from pytest_django.fixtures import Settings

from accounts.tests.factories import UserFactory
from stats.services.team_logos import (
    MAX_DOWNLOAD_BYTES,
    MAX_LOGO_BYTES,
    download_logo,
    logo_file,
)
from stats.tests.factories import TeamFactory

pytestmark = pytest.mark.django_db

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture(autouse=True)
def media_root(tmp_path: Path, settings: Settings) -> Path:
    """Point MEDIA_ROOT at a temporary directory."""
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


def _transport(
    status: int = 200, content_type: str = "image/png", body: bytes = PNG
) -> httpx.MockTransport:
    """Return a transport that answers every request the same way."""
    return httpx.MockTransport(
        lambda request: httpx.Response(
            status, content=body, headers={"content-type": content_type}
        )
    )


def test_download_saves_the_logo_under_media_root(media_root: Path) -> None:
    """A good response is written to team-logos/<id>.png."""
    team = TeamFactory.create(cfbd_id=7)
    path = download_logo(
        team, "https://logos.example.com/7.png", transport=_transport()
    )
    assert path == "team-logos/7.png"
    assert (media_root / path).read_bytes() == PNG


@pytest.mark.parametrize(
    ("url", "transport"),
    [
        ("http://logos.example.com/7.png", _transport()),
        ("https://logos.example.com/7.png", _transport(status=404)),
        ("https://logos.example.com/7.svg", _transport(content_type="image/svg+xml")),
        (
            "https://logos.example.com/7.png",
            _transport(body=b"0" * (MAX_DOWNLOAD_BYTES + 1)),
        ),
    ],
    ids=["not-https", "http-error", "svg-refused", "over-download-cap"],
)
def test_download_refuses_bad_logos(url: str, transport: httpx.MockTransport) -> None:
    """Non-https URLs, errors, unsupported types and oversize files give None."""
    assert download_logo(TeamFactory.create(), url, transport=transport) is None


def test_download_downscales_an_oversized_logo(media_root: Path) -> None:
    """A real image over the stored limit is shrunk to fit, not dropped."""
    # Random noise does not compress, so this PNG is well over the limit.
    image = Image.frombytes("RGB", (900, 900), secrets.token_bytes(900 * 900 * 3))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    assert MAX_LOGO_BYTES < len(buffer.getvalue()) < MAX_DOWNLOAD_BYTES
    team = TeamFactory.create(cfbd_id=2166)
    path = download_logo(
        team,
        "https://logos.example.com/2166.png",
        transport=_transport(body=buffer.getvalue()),
    )
    assert path == "team-logos/2166.png"
    stored = (media_root / path).read_bytes()
    assert len(stored) <= MAX_LOGO_BYTES
    with Image.open(io.BytesIO(stored)) as shrunk:
        assert max(shrunk.size) < 900


def test_download_skips_an_oversized_corrupt_logo() -> None:
    """Oversized bytes that are not an image are skipped, not stored."""
    result = download_logo(
        TeamFactory.create(),
        "https://logos.example.com/1.png",
        transport=_transport(body=b"0" * (MAX_LOGO_BYTES + 1)),
    )
    assert result is None


def test_download_survives_a_network_error() -> None:
    """A transport failure is logged and returns None, not raised."""

    def boom(request: httpx.Request) -> httpx.Response:
        """Fail like a dropped connection."""
        raise httpx.ConnectError("down")

    assert (
        download_logo(
            TeamFactory.create(),
            "https://logos.example.com/1.png",
            transport=httpx.MockTransport(boom),
        )
        is None
    )


def test_logo_file_rejects_paths_outside_media_root(media_root: Path) -> None:
    """A stored path that climbs out of MEDIA_ROOT is never served."""
    (media_root.parent / "secret.png").write_bytes(PNG)
    team = TeamFactory.create(logo_path="../secret.png")
    assert logo_file(team) is None


def test_logo_file_needs_an_existing_known_file() -> None:
    """Blank, missing and unknown-extension paths give None."""
    assert logo_file(TeamFactory.create(logo_path="")) is None
    assert logo_file(TeamFactory.create(logo_path="team-logos/9.png")) is None


def _team_with_logo(media_root: Path) -> int:
    """Create a team whose logo file exists; return its CFBD id."""
    (media_root / "team-logos").mkdir()
    (media_root / "team-logos" / "5.png").write_bytes(PNG)
    return TeamFactory.create(cfbd_id=5, logo_path="team-logos/5.png").cfbd_id


@pytest.mark.parametrize("who", ["anonymous", "owner", "other", "staff"])
def test_logo_view_is_public(who: str, client: Client, media_root: Path) -> None:
    """Anonymous, regular and staff users all get the image with cache headers."""
    cfbd_id = _team_with_logo(media_root)
    if who != "anonymous":
        user = UserFactory.create(staff=(who == "staff"))
        client.force_login(user)
    response = client.get(reverse("stats:team-logo", args=[cfbd_id]))
    assert response.status_code == 200
    assert response["Content-Type"] == "image/png"
    assert "max-age" in response["Cache-Control"]
    assert b"".join(response.streaming_content) == PNG  # ty: ignore[missing-attribute]  # FileResponse streams


def test_logo_view_404s_without_a_logo(client: Client) -> None:
    """A team without a downloaded logo, or an unknown team, is a 404."""
    team = TeamFactory.create()
    assert (
        client.get(reverse("stats:team-logo", args=[team.cfbd_id])).status_code == 404
    )
    assert client.get(reverse("stats:team-logo", args=[999999])).status_code == 404
