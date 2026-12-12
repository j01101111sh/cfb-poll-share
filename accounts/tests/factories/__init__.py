"""factory_boy factories for the accounts app, one module per model."""

from accounts.tests.factories.invite import InviteFactory
from accounts.tests.factories.invite_redemption import InviteRedemptionFactory
from accounts.tests.factories.notification import (
    NotificationFactory,
    NotificationPreferenceFactory,
)
from accounts.tests.factories.password_reset_link import PasswordResetLinkFactory
from accounts.tests.factories.setup_token import SetupTokenFactory
from accounts.tests.factories.user import UserFactory
from accounts.tests.factories.webhook import (
    WebhookDeliveryFactory,
    WebhookEndpointFactory,
)

__all__ = [
    "InviteFactory",
    "InviteRedemptionFactory",
    "NotificationFactory",
    "NotificationPreferenceFactory",
    "PasswordResetLinkFactory",
    "SetupTokenFactory",
    "UserFactory",
    "WebhookDeliveryFactory",
    "WebhookEndpointFactory",
]
