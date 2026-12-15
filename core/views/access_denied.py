"""One answer for visitors who may not open a staff-only page."""

from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import resolve_url

# htmx 4 sends this header on every request it makes.
HTMX_REQUEST_HEADER = "HX-Request"


def refuse_access(request: HttpRequest) -> HttpResponse:
    """Answer a visitor the access rule turned away.

    Anonymous visitors are sent to sign in and come back afterwards. An htmx
    request gets an ``HX-Redirect`` so the login page replaces the whole
    window instead of being swapped into one panel. A signed-in user without
    the right is told the page does not exist, so staff pages stay invisible.

    Raises:
        Http404: If the visitor is signed in.
    """
    if request.user.is_authenticated:
        raise Http404
    redirect = redirect_to_login(request.get_full_path())
    if request.headers.get(HTMX_REQUEST_HEADER) is not None:
        response = HttpResponse(status=204)
        response["HX-Redirect"] = resolve_url(redirect["Location"])
        return response
    return redirect
