"""Every data model is in the admin, and the API records read well there (#650)."""

import json
from html import unescape
from typing import Any

import pytest
from django.apps import apps
from django.contrib import admin
from django.db.models import Model
from django.test import Client, RequestFactory
from django.urls import reverse

from accounts.tests.factories import (
    InviteFactory,
    UserFactory,
    WebhookEndpointFactory,
)
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.admin import ReadOnlyModelAdmin
from predictions.models import GradeResult, ModelAuditEvent, ModelComment
from predictions.tests.factories import ModelCommentFactory
from stats.models import ApiCallLog, Game, RawBody, RawResponse, SyncRun, Team
from stats.tests.factories import (
    ApiCallLogFactory,
    GameFactory,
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


def _admins() -> list[tuple[type[Model], admin.ModelAdmin[Any]]]:
    """Return ``(model, admin)`` for every project model's registered admin."""
    return [(m, a) for m, a in admin.site._registry.items() if m in _models()]


def test_admins_are_read_only_unless_they_say_why() -> None:
    """A new admin must be read-only, or name its reason for allowing edits."""
    offenders = [
        type(a).__name__
        for _, a in _admins()
        if not isinstance(a, ReadOnlyModelAdmin)
        and not getattr(a, "writable_reason", "")
    ]
    assert not offenders


def test_writable_admins_are_the_documented_exceptions() -> None:
    """Only these models may be edited by hand; grow the list on purpose."""
    writable = {
        m.__name__ for m, a in _admins() if not isinstance(a, ReadOnlyModelAdmin)
    }
    assert writable == {
        "SiteSetting",
        "User",
        "Category",
        "ModelComment",
        "Post",
        "Thread",
    }


def test_superusers_cannot_add_or_change_read_only_models(client: Client) -> None:
    """Even a superuser gets 403 on add and change for a derived-data model."""
    game = GameFactory.create()
    _superuser(client)
    assert client.get(_page(Game, "add")).status_code == 403
    assert client.post(_page(Game, "change", game.pk), {}).status_code == 403


def test_delete_permission_is_unchanged() -> None:
    """Models deletable before still are; the append-only logs still are not."""
    rf = RequestFactory()
    request = rf.get("/")
    request.user = UserFactory.build(superuser=True)
    registry = admin.site._registry
    assert registry[Game].has_delete_permission(request)
    assert registry[Team].has_delete_permission(request)
    assert not registry[ModelAuditEvent].has_delete_permission(request)
    assert not registry[GradeResult].has_delete_permission(request)


def test_moderation_admin_only_edits_its_flag(client: Client) -> None:
    """A comment's body is read-only; the hidden flag is the editable field."""
    comment = ModelCommentFactory.create()
    _superuser(client)
    model_admin = admin.site._registry[ModelComment]
    request = RequestFactory().get("/")
    readonly = model_admin.get_readonly_fields(request, comment)
    assert "body" in readonly
    assert "hidden_at" not in readonly
    assert client.get(_page(ModelComment, "add")).status_code == 403
