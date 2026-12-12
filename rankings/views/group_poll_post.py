"""The Group Poll as a Reddit or Discord post, shown for copying or downloaded."""

from typing import Any, override
from urllib.parse import urlencode

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.views.generic import TemplateView

from core.services.export_limit import (
    TOO_MANY_EXPORTS,
    ExportRateLimitedError,
    count_export,
)
from core.services.export_stream import as_download, export_filename
from rankings.services.group_poll_page import (
    GroupPollPage,
    build_page,
    discord_table,
    find_release,
    reddit_table,
)
from rankings.views.group_poll import TITLE

KINDS = ("reddit", "discord")


class GroupPollPostView(LoginRequiredMixin, TemplateView):
    """Show the poll as text for ``?kind=reddit`` (default) or ``discord``.

    ``?download=1`` saves it as a file and counts toward the export rate limit;
    viewing does not, since the page already shows the poll.
    """

    template_name = "rankings/group_poll_post.html"

    def _page(self) -> GroupPollPage:
        """Return the chosen poll, or 404 when none has been built."""
        release = find_release(
            self.request.GET.get("season", ""), self.request.GET.get("week", "")
        )
        if release is None:
            raise Http404
        return build_page(release)

    def _kind(self) -> str:
        """Return the chosen kind, defaulting to Reddit."""
        kind = self.request.GET.get("kind", "reddit")
        return kind if kind in KINDS else "reddit"

    def _text(self, page: GroupPollPage, kind: str) -> str:
        """Return the post text for ``kind``."""
        return (
            discord_table(page, TITLE)
            if kind == "discord"
            else reddit_table(page, TITLE)
        )

    @override
    def get(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Render the page, or the file when ``download`` is set."""
        if request.GET.get("download", "") == "":
            return super().get(request, *args, **kwargs)
        user_pk = request.user.pk
        if user_pk is None:  # LoginRequiredMixin makes this unreachable
            raise PermissionDenied
        try:
            count_export(user_pk)
        except ExportRateLimitedError as error:
            response = HttpResponse(
                TOO_MANY_EXPORTS, status=429, content_type="text/plain"
            )
            response["Retry-After"] = str(error.retry_after)
            return response
        page, kind = self._page(), self._kind()
        return as_download(
            HttpResponse(
                self._text(page, kind), content_type="text/markdown; charset=utf-8"
            ),
            export_filename(f"group-poll-{kind}", page.season, "md"),
        )

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the post text and the links between kinds and back to the poll."""
        context = super().get_context_data(**kwargs)
        page, kind = self._page(), self._kind()
        base = {"season": str(page.season), "week": page.key}
        context.update(
            page=page,
            kind=kind,
            post=self._text(page, kind),
            download_query=urlencode({**base, "kind": kind, "download": "1"}),
            poll_query=urlencode(base),
            reddit_query=urlencode({**base, "kind": "reddit"}),
            discord_query=urlencode({**base, "kind": "discord"}),
        )
        return context
