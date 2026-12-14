"""Admin registrations for the accounts app, one module per model."""

from accounts.admin.invite import InviteAdmin
from accounts.admin.invite_redemption import InviteRedemptionAdmin
from accounts.admin.notification import NotificationAdmin
from accounts.admin.notification_preference import NotificationPreferenceAdmin
from accounts.admin.password_reset_link import PasswordResetLinkAdmin
from accounts.admin.setup_token import SetupTokenAdmin
from accounts.admin.user import UserAdmin
from accounts.admin.webhook_delivery import WebhookDeliveryAdmin
from accounts.admin.webhook_endpoint import WebhookEndpointAdmin

__all__ = [
    "InviteAdmin",
    "InviteRedemptionAdmin",
    "NotificationAdmin",
    "NotificationPreferenceAdmin",
    "PasswordResetLinkAdmin",
    "SetupTokenAdmin",
    "UserAdmin",
    "WebhookDeliveryAdmin",
    "WebhookEndpointAdmin",
]
