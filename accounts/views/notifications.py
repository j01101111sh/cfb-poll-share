"""The signed-in member's notification inbox."""

from typing import Any, cast, override
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseRedirect,
)
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import TemplateView

from accounts.models import User
from accounts.services import notifications
from accounts.services.notifications import InboxFilter

PAGE_SIZE = 25
# Longest digit string read from a form: any real id fits, and int() refuses huge ones.
MAX_DIGITS = 18


def _is_number(value: str) -> bool:
    """Return whether a form value is a whole number that is safe to convert."""
    return len(value) <= MAX_DIGITS and value.isdecimal()


def _inbox_url(request: HttpRequest) -> str:
    """Return the inbox with the filter and page the action was taken from.

    A page that no longer exists shows the last one, so deleting the only item
    on a page goes back to the previous page.
    """
    query: dict[str, str | int] = {}
    show = InboxFilter.parse(request.POST.get("show"))
    if show is not InboxFilter.ALL:
        query["show"] = show.value
    page = request.POST.get("page", "")
    if _is_number(page) and int(page) > 1:
        query["page"] = int(page)
    url = reverse("accounts:notifications")
    return f"{url}?{urlencode(query)}" if query else url


class InboxView(LoginRequiredMixin, TemplateView):
    """List the member's own notifications, newest first."""

    template_name = "accounts/notifications.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add one page of the member's own notifications and the filter bar."""
        context = super().get_context_data(**kwargs)
        user = cast(User, self.request.user)
        show = InboxFilter.parse(self.request.GET.get("show"))
        summary = notifications.inbox_summary(user)
        context["show"] = show.value
        context["summary"] = summary
        context["shown_count"] = {
            InboxFilter.ALL: summary.total,
            InboxFilter.MEMBER: summary.member,
            InboxFilter.STAFF: summary.staff,
        }[show]
        context["filters"] = [
            (InboxFilter.ALL.value, "All", summary.total),
            (InboxFilter.MEMBER.value, "Member", summary.member),
            (InboxFilter.STAFF.value, "Staff", summary.staff),
        ]
        context["page_obj"] = Paginator(
            notifications.inbox(user, show), PAGE_SIZE
        ).get_page(self.request.GET.get("page"))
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
        return HttpResponseRedirect(_inbox_url(request))


class NotificationReadAllView(_PostOnlyView):
    """Mark every notification read."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Mark all read and return to the inbox."""
        count = notifications.mark_all_read(cast(User, request.user))
        messages.success(
            request, f"Marked {count} notification{'s' * (count != 1)} read."
        )
        return HttpResponseRedirect(_inbox_url(request))


class NotificationDeleteAllView(_PostOnlyView):
    """Delete everything the confirmed filter showed."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Delete them and return to the first page of the same filter.

        The filter must be named exactly: falling back to "all" here would
        delete more than the member confirmed.
        """
        up_to = request.POST.get("up_to", "")
        show = request.POST.get("show", "")
        if not _is_number(up_to) or show not in set(InboxFilter):
            return HttpResponseBadRequest("Reload the inbox and try again.")
        chosen = InboxFilter(show)
        count = notifications.delete_all(
            cast(User, request.user), up_to=int(up_to), show=chosen
        )
        messages.success(request, f"Deleted {count} notification{'s' * (count != 1)}.")
        url = reverse("accounts:notifications")
        if chosen is not InboxFilter.ALL:
            url = f"{url}?{urlencode({'show': chosen.value})}"
        return HttpResponseRedirect(url)


class NotificationDeleteView(_PostOnlyView):
    """Delete one notification."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Delete it, or 404 if it is not the member's."""
        if not notifications.delete_notification(cast(User, request.user), pk):
            raise Http404
        return HttpResponseRedirect(_inbox_url(request))
