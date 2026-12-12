"""Report a post, and the staff queue of reports."""

import logging
from typing import Any, cast, override

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from accounts.models import User
from forum.forms.report import ReportForm
from forum.models import Post, PostReport
from forum.services import access
from forum.services.reports import (
    CannotReportError,
    dismiss_report,
    open_reports,
    report_post,
)

logger = logging.getLogger(__name__)

PAGE_SIZE = 25


class PostReportView(LoginRequiredMixin, View):
    """Show the report form and record the report on POST."""

    def _post(self, request: HttpRequest, pk: int) -> Post:
        """Return the post, or 404 when the member cannot open its thread."""
        post = get_object_or_404(Post.objects.select_related("thread", "author"), pk=pk)
        if not access.can_view_thread(request.user, post.thread):
            raise Http404
        return post

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Show the form."""
        return render(
            request,
            "forum/report.html",
            {"post": self._post(request, pk), "form": ReportForm()},
        )

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Record the report and go back to the thread."""
        target = self._post(request, pk)
        form = ReportForm(request.POST)
        if form.is_valid():
            try:
                report_post(
                    cast(User, request.user),
                    target,
                    reason=form.cleaned_data["reason"],
                    details=form.cleaned_data["details"],
                )
            except CannotReportError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, "Thanks. Staff will take a look.")
                return HttpResponseRedirect(
                    reverse("forum:thread", args=[target.thread.slug])
                )
        return render(
            request, "forum/report.html", {"post": target, "form": form}, status=400
        )


class ReportQueueView(LoginRequiredMixin, TemplateView):
    """Staff only: the reports nobody has handled yet."""

    template_name = "forum/reports.html"

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the open reports; 403 for anyone but staff."""
        context = super().get_context_data(**kwargs)
        reports = open_reports(cast(User, self.request.user))
        context["page_obj"] = Paginator(reports, PAGE_SIZE).get_page(
            self.request.GET.get("page")
        )
        return context


class ReportDismissView(LoginRequiredMixin, View):
    """Staff only: mark a report handled without touching the post."""

    http_method_names = ["post"]  # noqa: RUF012  # Django declares this as a plain list

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Dismiss the report and return to the queue."""
        report = get_object_or_404(PostReport, pk=pk)
        dismiss_report(cast(User, request.user), report)
        messages.success(request, "Report dismissed.")
        return HttpResponseRedirect(reverse("forum:reports"))
