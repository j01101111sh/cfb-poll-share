"""Helpers for tests of streamed exports."""

from django.http import StreamingHttpResponse
from django.http.response import HttpResponseBase


def read_stream(response: HttpResponseBase) -> str:
    """Return the whole body of a streaming ``response`` as text."""
    assert isinstance(response, StreamingHttpResponse)
    # A sync view streams bytes; the type stub also allows an async iterator.
    chunks: list[bytes] = [bytes(c) for c in response]
    return b"".join(chunks).decode()
