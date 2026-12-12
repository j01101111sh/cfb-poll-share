"""Factories for webhook endpoints and deliveries."""

import factory
from factory.django import DjangoModelFactory

from accounts.models import (
    WebhookDelivery,
    WebhookEndpoint,
    WebhookEvent,
    WebhookProvider,
)
from core.services import secret_values

# A made-up webhook URL whose last path part stands in for the secret token.
EXAMPLE_URL = "https://hooks.example.com/services/T0/B0/token-0123456789"


class WebhookEndpointFactory(DjangoModelFactory[WebhookEndpoint]):
    """Build an enabled generic endpoint that takes every event."""

    class Meta:
        """Factory options."""

        model = WebhookEndpoint

    name = factory.Sequence(lambda n: f"Endpoint {n}")
    provider = WebhookProvider.GENERIC
    url_encrypted = factory.LazyFunction(lambda: secret_values.encrypt(EXAMPLE_URL))


class WebhookDeliveryFactory(DjangoModelFactory[WebhookDelivery]):
    """Build a waiting delivery for a new endpoint."""

    class Meta:
        """Factory options."""

        model = WebhookDelivery

    endpoint = factory.SubFactory(WebhookEndpointFactory)
    event = WebhookEvent.SYNC_FAILED
    title = "A sync failed"
    body = "Check the operations page."
    link = "/ops/"
