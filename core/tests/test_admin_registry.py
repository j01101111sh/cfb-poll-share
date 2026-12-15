"""Every data model is in the admin, and the API records read well there (#650)."""

import json
from html import unescape

import pytest
from django.apps import apps
from django.contrib import admin
from django.db.models import Model
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import (
    InviteFactory,
    UserFactory,
    WebhookEndpointFactory,
)
from accounts.tests.factories.user import DEFAULT_PASSWORD
from stats.models import ApiCallLog, RawBody, RawResponse, SyncRun
from stats.tests.factories import (
    ApiCallLogFactory,
    RawBodyFactory,
    RawResponseFactory,
    SyncRunFactory,
)

pytestmark = pytest.mark.django_db

PROJECT_APPS = {"core", "accounts", "stats", "rankings", "predictions", "forum"}


def _models() -> list[type[Model]]:
    """Return every model the project's own apps define."""
    return [m for m in apps.get_models() if m._meta.app_label in PROJECT_APPS]


def _superuser(client: Client) -> Client:
    """Sign ``client`` in as a superuser and return it."""
    user = UserFactory.create(superuser=True)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _page(model: type[Model], name: str, *args: object) -> str:
    """Return the admin URL ``name`` (``changelist`` or ``change``) for ``model``."""
    opts = model._meta
    return reverse(f"admin:{opts.app_label}_{opts.model_name}_{name}", args=args)


def test_every_data_model_is_registered() -> None:
    """A new model without an admin registration fails this test."""
    missing = [m.__name__ for m in _models() if m not in admin.site._registry]
    assert not missing


@pytest.mark.parametrize("model", _models(), ids=lambda m: m.__name__)
def test_changelist_renders(client: Client, model: type[Model]) -> None:
    """Each model's list page loads for a superuser, even with no rows."""
    assert _superuser(client).get(_page(model, "changelist")).status_code == 200


def test_api_call_log_page_is_readable(client: Client) -> None:
    """Params are indented JSON and a successful call links to its response."""
    call = RawResponseFactory.create(
        call=ApiCallLogFactory.create(params={"year": 2025, "week": 3})
    ).call
    _superuser(client)
    listing = client.get(_page(ApiCallLog, "changelist")).content.decode()
    assert "week=3, year=2025" in listing
    page = unescape(client.get(_page(ApiCallLog, "change", call.pk)).content.decode())
    assert '"week": 3' in page
    assert "View the archived response" in page


def test_api_call_log_without_a_response(client: Client) -> None:
    """A call with no archived body says so."""
    call = ApiCallLogFactory.create(status_code=400, outcome="http_error")
    page = _superuser(client).get(_page(ApiCallLog, "change", call.pk))
    assert b"None kept" in page.content


def test_raw_response_shows_the_decoded_body(client: Client) -> None:
    """The gzip body is decoded and pretty-printed on the change page."""
    response = RawResponseFactory.create(
        body=RawBodyFactory.create(payload=json.dumps({"teams": [1]}).encode())
    )
    page = unescape(
        _superuser(client)
        .get(_page(RawResponse, "change", response.pk))
        .content.decode()
    )
    assert '"teams": [\n    1\n  ]' in page


def test_raw_body_shows_decoded_text_and_lists_without_bytes(client: Client) -> None:
    """The body page decodes the bytes, and the list page loads without them."""
    body = RawBodyFactory.create(payload=json.dumps({"k": "v"}).encode())
    _superuser(client)
    assert client.get(_page(RawBody, "changelist")).status_code == 200
    page = unescape(client.get(_page(RawBody, "change", body.pk)).content.decode())
    assert '"k": "v"' in page


def test_sync_run_page_links_to_its_calls(client: Client) -> None:
    """A run's admin page links to the ops page that lists its API calls."""
    run = SyncRunFactory.create()
    page = _superuser(client).get(_page(SyncRun, "change", run.pk)).content.decode()
    assert reverse("core:ops-sync-run", args=[run.pk]) in page


def test_secrets_are_not_shown_and_rows_are_read_only(client: Client) -> None:
    """Webhook secrets and invite hashes never render, and cannot be edited."""
    endpoint = WebhookEndpointFactory.create()
    invite = InviteFactory.create()
    _superuser(client)
    for obj in (endpoint, invite):
        model = type(obj)
        page = client.get(_page(model, "change", obj.pk)).content.decode()
        assert "encrypted" not in page.lower()
        assert "token_hash" not in page
        assert client.get(_page(model, "add")).status_code == 403
        assert client.post(_page(model, "change", obj.pk), {}).status_code == 403
