"""The signed-in member's notification inbox."""

from typing import Any, cast, override

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import TemplateView

from accounts.models import User
from accounts.services import notifications

PAGE_SIZE = 25


class InboxView(LoginRequiredMixin, TemplateView):
    """List the member's own notifications, newest first."""

    template_name = "accounts/notifications.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add one page of the member's own notifications."""
        context = super().get_context_data(**kwargs)
        user = cast(User, self.request.user)
        context["page_obj"] = Paginator(notifications.inbox(user), PAGE_SIZE).get_page(
            self.request.GET.get("page")
        )
        return context


class _PostOnlyView(LoginRequiredMixin, View):
    """Base for the inbox actions: POST only, always for the signed-in member."""

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list


class NotificationOpenView(_PostOnlyView):
    """Mark one notification read, then go to the page it is about."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Mark it read and redirect to its link, or back to the inbox."""
        notification = notifications.mark_read(cast(User, request.user), pk)
        if notification is None:
            raise Http404
        target = notification.link
        if target and url_has_allowed_host_and_scheme(target, allowed_hosts=None):
            return HttpResponseRedirect(target)
        return HttpResponseRedirect(reverse("accounts:notifications"))


class NotificationReadAllView(_PostOnlyView):
    """Mark every notification read."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Mark all read and return to the inbox."""
        count = notifications.mark_all_read(cast(User, request.user))
        messages.success(
            request, f"Marked {count} notification{'s' * (count != 1)} read."
        )
        return HttpResponseRedirect(reverse("accounts:notifications"))


class NotificationDeleteView(_PostOnlyView):
    """Delete one notification."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Delete it, or 404 if it is not the member's."""
        if not notifications.delete_notification(cast(User, request.user), pk):
            raise Http404
        return HttpResponseRedirect(reverse("accounts:notifications"))
