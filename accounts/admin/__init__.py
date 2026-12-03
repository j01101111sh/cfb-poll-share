"""Admin registrations for the accounts app, one module per model."""

from accounts.admin.password_reset_link import PasswordResetLinkAdmin
from accounts.admin.user import UserAdmin

__all__ = ["PasswordResetLinkAdmin", "UserAdmin"]
