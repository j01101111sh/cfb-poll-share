"""Factory for saved runtime settings."""

import factory
from factory.django import DjangoModelFactory

from config.runtime_settings import RUNTIME_SETTINGS, RUNTIME_SETTINGS_BY_KEY
from core.models import SiteSetting

# Secrets cannot be saved through the model's validation, so rows never use them.
_EDITABLE_KEYS = [setting.key for setting in RUNTIME_SETTINGS if not setting.secret]


class SiteSettingFactory(DjangoModelFactory[SiteSetting]):
    """Build a row for each editable setting in turn, holding its default value."""

    class Meta:
        """Factory options."""

        model = SiteSetting

    key = factory.Iterator(_EDITABLE_KEYS)
    value = factory.LazyAttribute(
        lambda row: RUNTIME_SETTINGS_BY_KEY[row.key].serialize(
            RUNTIME_SETTINGS_BY_KEY[row.key].default
        )
    )
