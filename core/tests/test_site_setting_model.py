"""Tests for the ``SiteSetting`` model's validation."""

import pytest
from django.core.exceptions import ValidationError

from core.models import SiteSetting
from core.services import secret_values
from core.tests.factories import SiteSettingFactory

pytestmark = pytest.mark.django_db


def test_factory_rows_are_valid_and_unique() -> None:
    """Each factory row validates and takes a different key."""
    first, second = SiteSettingFactory.create_batch(2)
    first.full_clean()
    second.full_clean()
    assert first.key != second.key


def test_string_form_is_the_key() -> None:
    """A row prints as its key."""
    assert str(SiteSetting(key="SYNC_ENABLED")) == "SYNC_ENABLED"


@pytest.mark.parametrize(
    ("key", "value", "field"),
    [
        ("NOT_A_SETTING", "x", "key"),
        ("CFBD_API_KEY", "abc", "value"),
        ("REGISTRATION_MODE", "sometimes", "value"),
        ("SYNC_STATUS_INTERVAL_MINUTES", "0", "value"),
        ("SYNC_STATUS_INTERVAL_MINUTES", "soon", "value"),
        ("SYNC_ENABLED", "maybe", "value"),
    ],
)
def test_invalid_rows_are_rejected(key: str, value: str, field: str) -> None:
    """Unknown keys, plaintext secrets and unparsable values fail validation."""
    with pytest.raises(ValidationError) as caught:
        SiteSetting(key=key, value=value).full_clean()
    assert field in caught.value.message_dict


def test_encrypted_secret_row_is_valid() -> None:
    """A secret saved as a token passes validation."""
    SiteSetting(key="CFBD_API_KEY", value=secret_values.encrypt("abc")).full_clean()
