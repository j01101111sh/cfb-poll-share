"""Staff pages to manage outgoing webhook endpoints."""

from typing import Any, override

from django.contrib import messages
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.functional import cached_property
from django.views import View
from django.views.generic import FormView, TemplateView

from accounts.models import DeliveryStatus, User, WebhookDelivery, WebhookEndpoint
from accounts.services import webhook_endpoints, webhooks
from accounts.services.webhook_targets import UnsafeTargetError
from core.forms.webhook_endpoint import WebhookEndpointForm
from core.views.ops_access import StaffOnlyMixin

RECENT_DELIVERIES = 10


class OpsWebhooksView(StaffOnlyMixin, TemplateView):
    """List the endpoints with their host and latest deliveries."""

    template_name = "core/ops_webhooks.html"

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Describe each endpoint without ever revealing its URL or secret."""
        context = super().get_context_data(**kwargs)
        # The newest delivery of every endpoint, in one query.
        latest = {
            delivery.endpoint_id: delivery
            for delivery in WebhookDelivery.objects.order_by(
                "endpoint_id", "-created_at", "-pk"
            ).distinct("endpoint_id")
        }
        rows = []
        for endpoint in WebhookEndpoint.objects.all():
            rows.append(
                {
                    "endpoint": endpoint,
                    "host": webhook_endpoints.display_host(endpoint),
                    "has_secret": bool(endpoint.secret_encrypted),
                    "last": latest.get(endpoint.pk),
                }
            )
        context["rows"] = rows
        return context


class OpsWebhookFormView(StaffOnlyMixin, FormView[WebhookEndpointForm]):
    """Add an endpoint, or change the one named in the URL."""

    form_class = WebhookEndpointForm
    template_name = "core/ops_webhook_form.html"

    @cached_property
    def _endpoint(self) -> WebhookEndpoint | None:
        """Return the endpoint being edited, or ``None`` when adding."""
        pk = self.kwargs.get("pk")
        return None if pk is None else get_object_or_404(WebhookEndpoint, pk=pk)

    @override
    def get_form_kwargs(self) -> dict[str, Any]:
        """Pass the endpoint being edited to the form."""
        kwargs = super().get_form_kwargs()
        kwargs["endpoint"] = self._endpoint
        return kwargs

    @override
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the endpoint and its recent deliveries for the edit page."""
        context = super().get_context_data(**kwargs)
        endpoint = self._endpoint
        context["endpoint"] = endpoint
        context["deliveries"] = (
            WebhookDelivery.objects.filter(endpoint=endpoint)[:RECENT_DELIVERIES]
            if endpoint
            else []
        )
        return context

    @override
    def form_valid(self, form: WebhookEndpointForm) -> HttpResponse:
        """Save the endpoint, or show why its URL was refused."""
        data = form.cleaned_data
        assert isinstance(self.request.user, User)  # nosec B101  # StaffOnlyMixin
        try:
            webhook_endpoints.save_endpoint(
                endpoint=self._endpoint,
                name=data["name"],
                provider=data["provider"],
                url=data["url"],
                secret=data["secret"],
                clear_secret=data["clear_secret"],
                events=data["events"],
                allow_private=data["allow_private"],
                enabled=data["enabled"],
                user=self.request.user,
            )
        except UnsafeTargetError as exc:
            form.add_error("url", str(exc))
            return self.form_invalid(form)
        messages.success(self.request, "The endpoint was saved.")
        return HttpResponseRedirect(reverse("core:ops-webhooks"))


class OpsWebhookDeleteView(StaffOnlyMixin, View):
    """Delete an endpoint and its delivery history."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Delete the endpoint and go back to the list."""
        endpoint = get_object_or_404(WebhookEndpoint, pk=pk)
        endpoint.delete()
        messages.success(request, "The endpoint was deleted.")
        return redirect("core:ops-webhooks")


class OpsWebhookTestView(StaffOnlyMixin, View):
    """Send one test message now and report the outcome."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Send the test message and go back to the list."""
        endpoint = get_object_or_404(WebhookEndpoint, pk=pk)
        delivery = webhooks.send_test(endpoint)
        if delivery.status == DeliveryStatus.SENT:
            messages.success(request, f"Test message sent to {endpoint.name}.")
        else:
            messages.error(
                request,
                f"Test to {endpoint.name} failed: {delivery.last_error or 'unknown'}.",
            )
        return redirect("core:ops-webhooks")
