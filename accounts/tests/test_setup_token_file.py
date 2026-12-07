"""Tests for exporting the setup token to a 0600 file in DATA_DIR."""

import io
import stat
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse
from pytest_django.fixtures import Settings

from accounts.models import SetupToken
from accounts.services import setup_token
from accounts.services.bootstrap import bootstrap_admin
from accounts.tests.factories import UserFactory
from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db


def token_path(data_dir: Path) -> Path:
    """Return the expected token file path under ``data_dir``."""
    return data_dir / "setup_token"


def test_write_token_file_is_private_and_holds_the_token(data_dir: Path) -> None:
    """The file is mode 0600, holds the token and leaves no temporary file."""
    path = setup_token.write_token_file("tok123")
    assert path == token_path(data_dir)
    assert path.read_text() == "tok123\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in data_dir.iterdir()] == ["setup_token"]


def test_write_token_file_replaces_a_stale_file(data_dir: Path) -> None:
    """A token left over from an earlier database is overwritten."""
    setup_token.write_token_file("old")
    setup_token.write_token_file("new")
    assert token_path(data_dir).read_text() == "new\n"


def test_write_token_file_can_be_turned_off(settings: Settings, data_dir: Path) -> None:
    """SETUP_TOKEN_FILE=false writes nothing."""
    settings.SETUP_TOKEN_FILE = False
    assert setup_token.write_token_file("tok123") is None
    assert not data_dir.exists()


def test_write_token_file_survives_an_unwritable_directory(
    settings: Settings, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An unwritable DATA_DIR logs a warning, without the token, and returns None."""
    blocker = tmp_path / "blocker"
    blocker.write_text("")
    settings.DATA_DIR = blocker / "data"
    assert setup_token.write_token_file("tok123") is None
    assert "Could not write the setup token file" in caplog.text
    assert "tok123" not in caplog.text


def test_bootstrap_writes_the_file_and_announces_its_path(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no admin, the token is saved and the banner names the file."""
    bootstrap_admin()
    token = SetupToken.objects.get().token
    assert token_path(data_dir).read_text().strip() == token
    err = capsys.readouterr().err
    assert str(token_path(data_dir)) in err


def test_announce_omits_the_file_line_without_a_file() -> None:
    """No file, no "saved to" line."""
    stream = io.StringIO()
    setup_token.announce("tok123", stream=stream)
    assert "Also saved to" not in stream.getvalue()


def test_discard_tokens_removes_the_file(data_dir: Path) -> None:
    """Discarding tokens deletes the file, and doing it twice is fine."""
    setup_token.write_token_file("tok123")
    setup_token.discard_tokens()
    setup_token.discard_tokens()
    assert not token_path(data_dir).exists()


def test_bootstrap_removes_the_file_once_an_admin_exists(data_dir: Path) -> None:
    """A restart after the admin exists cleans up a leftover file."""
    setup_token.write_token_file("tok123")
    UserFactory(is_superuser=True, is_staff=True)
    bootstrap_admin()
    assert not token_path(data_dir).exists()


def test_claiming_the_admin_removes_the_file(client: Client, data_dir: Path) -> None:
    """Completing /setup/ deletes the token file along with the token row."""
    bootstrap_admin()
    token = SetupToken.objects.get().token
    assert token_path(data_dir).exists()
    password = new_password()
    response = client.post(
        reverse("setup"),
        {
            "token": token,
            "username": "boss",
            "password": password,
            "password_confirm": password,
        },
    )
    assert response.status_code == 302
    assert not token_path(data_dir).exists()
