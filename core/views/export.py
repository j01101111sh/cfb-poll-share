"""Base view for downloads that stream a table (E11-05)."""

import logging
from abc import ABC, abstractmethod

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.views import View

from core.services.export_limit import (
    TOO_MANY_EXPORTS,
    ExportRateLimitedError,
    count_export,
)
from core.services.export_stream import (
    ExportTable,
    InvalidExportFormatError,
    parse_format,
    stream_export,
)

logger = logging.getLogger(__name__)


class ExportView(LoginRequiredMixin, View, ABC):
    """Stream one export in the format named by ``?format=`` (csv by default).

    Only signed-in members may export, because the warehouse is licensed for
    private use. A subclass builds the table in ``build_export`` and enforces
    its own visibility rules there, raising ``Http404`` or ``PermissionDenied``.
    Those checks run before the rate limit, so a refused request costs nothing.
    """

    @abstractmethod
    def build_export(self, request: HttpRequest, **kwargs: object) -> ExportTable:
        """Return the table to send. Must be lazy: no row is read yet."""

    def get(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponseBase:
        """Check the format, the viewer's access and the limit, then stream."""
        try:
            fmt = parse_format(request.GET.get("format"))
        except InvalidExportFormatError:
            # A fixed message: nothing from the exception or the request is echoed.
            return HttpResponse(
                "Unknown format. Use csv, json or ndjson.",
                status=400,
                content_type="text/plain",
            )
        table = self.build_export(request, **kwargs)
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
        logger.info(
            "Export started: user=%s entity=%s format=%s",
            request.user.pk,
            table.entity,
            fmt.value,
        )
        return stream_export(table, fmt)
