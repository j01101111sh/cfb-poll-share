"""Tests for the run_startup_hooks management command."""

from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from pytest_django.fixtures import Settings

from accounts.models import SetupToken

pytestmark = pytest.mark.django_db


def test_it_prepares_the_first_admin_setup(settings: Settings, tmp_path: Path) -> None:
    """On an empty database it runs the hooks, leaving a setup token to use."""
    settings.ADMIN_USERNAME = ""
    settings.ADMIN_PASSWORD = ""  # nosec B105  # empty: no env admin
    settings.DATA_DIR = str(tmp_path)
    out = StringIO()
    call_command("run_startup_hooks", stdout=out)
    assert "Startup hooks done." in out.getvalue()
    assert SetupToken.objects.exists()


def test_it_is_idempotent(settings: Settings, tmp_path: Path) -> None:
    """Running it twice keeps the one token."""
    settings.ADMIN_USERNAME = ""
    settings.ADMIN_PASSWORD = ""  # nosec B105  # empty: no env admin
    settings.DATA_DIR = str(tmp_path)
    call_command("run_startup_hooks", stdout=StringIO())
    call_command("run_startup_hooks", stdout=StringIO())
    assert SetupToken.objects.count() == 1
