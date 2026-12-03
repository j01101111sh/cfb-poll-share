"""factory_boy factories for the accounts app, one module per model."""

from accounts.tests.factories.password_reset_link import PasswordResetLinkFactory
from accounts.tests.factories.user import UserFactory

__all__ = ["PasswordResetLinkFactory", "UserFactory"]
