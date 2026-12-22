"""Tests for ``RequestIdMiddleware``."""

import contextlib
import re

import pytest
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.test import Client, RequestFactory

from core.log.context import NO_REQUEST_ID, REQUEST_ID_META_KEY, get_request_id
from core.middleware.request_id import REQUEST_ID_HEADER, RequestIdMiddleware


def test_middleware_is_first() -> None:
    """The middleware runs before every other layer, so they all see the id."""
    assert settings.MIDDLEWARE[0] == "core.middleware.request_id.RequestIdMiddleware"


def test_id_is_current_during_request_and_cleared_after() -> None:
    """The view sees the id that the response header reports; it is reset after."""
    seen: list[str] = []

    def view(request: HttpRequest) -> HttpResponse:
        """Record the request id that is current while the view runs."""
        seen.append(get_request_id())
        return HttpResponse("ok")

    response = RequestIdMiddleware(view)(RequestFactory().get("/"))

    assert re.fullmatch(r"[0-9a-f]{16}", seen[0])
    assert response[REQUEST_ID_HEADER] == seen[0]
    assert get_request_id() == NO_REQUEST_ID


def test_id_is_reset_when_view_raises() -> None:
    """An exception in the view still restores the previous id."""

    def view(request: HttpRequest) -> HttpResponse:
        """Fail, as a broken view would."""
        raise RuntimeError("boom")

    with contextlib.suppress(RuntimeError):
        RequestIdMiddleware(view)(RequestFactory().get("/"))
    assert get_request_id() == NO_REQUEST_ID


@pytest.mark.django_db
def test_each_request_gets_a_new_id_and_client_header_is_ignored(
    client: Client,
) -> None:
    """Ids are unique per request, and a client cannot choose its own."""
    first = client.get("/nowhere/", headers={REQUEST_ID_HEADER: "forged"})
    second = client.get("/nowhere/")
    assert first[REQUEST_ID_HEADER] != "forged"
    assert first[REQUEST_ID_HEADER] != second[REQUEST_ID_HEADER]


def test_id_is_stored_on_the_request() -> None:
    """The id is kept in ``request.META`` for log lines written after the chain."""
    request = RequestFactory().get("/")
    response = RequestIdMiddleware(lambda _request: HttpResponse("ok"))(request)
    assert request.META[REQUEST_ID_META_KEY] == response[REQUEST_ID_HEADER]
