"""The self-service "email me a reset link" flow, on only when email is set up."""

import logging

from django.conf import settings
from django.core.mail import EmailMessage
from django.http import HttpRequest
from django.template.loader import render_to_string

from accounts.models import User
from accounts.services.client_ip import client_ip
from accounts.services.rate_limit import FailureLimit
from accounts.services.reset_links import issue_reset_link

logger = logging.getLogger(__name__)

# Requests per client address in one window. Every request counts, found or not.
MAX_REQUESTS_PER_IP = 5


def email_reset_enabled() -> bool:
    """Return whether an email server is configured, which turns this flow on."""
    return bool(settings.EMAIL_RESET_ENABLED)


def request_reset_email(request: HttpRequest, email: str) -> None:
    """Email a reset link to each active account that uses ``email``.

    Does nothing visible when no account matches, so the caller can answer the
    same way either way. Past the per-IP limit it sends nothing.
    """
    limit = FailureLimit(
        scope="reset-request",
        max_failures=MAX_REQUESTS_PER_IP,
        window_seconds=settings.LOGIN_FAILURE_WINDOW_SECONDS,
    )
    ip = client_ip(request)
    if limit.is_blocked(ip):
        logger.warning("Password reset email requests throttled: ip=%s", ip)
        return
    limit.record(ip)
    users = User.objects.filter(email__iexact=email, is_active=True).exclude(email="")
    for user in users:
        issued = issue_reset_link(user)
        body = render_to_string(
            "accounts/email/password_reset.txt",
            {
                "user": user,
                "reset_url": issued.url,
                "site_name": settings.SITE_NAME,
                "hours": settings.PASSWORD_RESET_TIMEOUT // 3600,
            },
        )
        EmailMessage(
            subject=f"Reset your {settings.SITE_NAME} password",
            body=body,
            to=[user.email],
        ).send()
        logger.info("Password reset email sent: user_id=%s", user.pk)
