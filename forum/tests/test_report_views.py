"""Tests for the report-a-post page and the staff report queue."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from forum.models import CategoryAccess, Post, PostReport
from forum.tests.factories import (
    CategoryFactory,
    PostFactory,
    PostReportFactory,
    ThreadFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def layout_manifest(recorded_manifest: None) -> None:
    """Let the pages render without ``npm run build``."""


def _post(**kwargs: object) -> Post:
    """Return a post in a thread somebody else started."""
    thread = ThreadFactory.create(**kwargs)
    return PostFactory.create(thread=thread)


def test_report_form_shows_the_post_and_a_cancel_link(client: Client) -> None:
    """The form quotes the post and links back to its thread."""
    post = _post()
    client.force_login(UserFactory.create())
    response = client.get(reverse("forum:report_post", args=[post.pk]))
    html = response.content.decode()
    assert response.status_code == 200
    assert "Report a post" in html
    assert reverse("forum:thread", args=[post.thread.slug]) in html
    assert 'name="reason"' in html
    assert 'name="details"' in html


def test_report_form_hides_a_post_in_a_thread_the_member_cannot_open(
    client: Client,
) -> None:
    """A staff-only thread is a 404 for a member, on GET and POST."""
    category = CategoryFactory.create(access=CategoryAccess.STAFF_ONLY)
    post = _post(category=category)
    client.force_login(UserFactory.create())
    url = reverse("forum:report_post", args=[post.pk])
    assert client.get(url).status_code == 404
    assert client.post(url, {"reason": "spam"}).status_code == 404
    assert not PostReport.objects.exists()


def test_invalid_report_shows_the_form_again_with_errors(client: Client) -> None:
    """A missing or unknown reason gives a 400 and a field error."""
    post = _post()
    client.force_login(UserFactory.create())
    response = client.post(
        reverse("forum:report_post", args=[post.pk]), {"reason": "bogus"}
    )
    assert response.status_code == 400
    assert "text-danger" in response.content.decode()
    assert not PostReport.objects.exists()


def test_reporting_your_own_post_is_refused_with_a_message(client: Client) -> None:
    """The service error is shown on the form and nothing is saved."""
    post = _post()
    client.force_login(post.author)  # ty: ignore[invalid-argument-type]  # factory sets author
    response = client.post(
        reverse("forum:report_post", args=[post.pk]), {"reason": "spam"}
    )
    assert response.status_code == 400
    assert "You cannot report your own post." in response.content.decode()
    assert not PostReport.objects.exists()


def test_a_second_report_by_the_same_member_replaces_the_first(
    client: Client,
) -> None:
    """Reporting again updates the one report instead of adding another."""
    post = _post()
    reporter = UserFactory.create()
    client.force_login(reporter)
    url = reverse("forum:report_post", args=[post.pk])
    client.post(url, {"reason": "spam"})
    client.post(url, {"reason": "abuse", "details": "  rude  "})
    report = PostReport.objects.get()
    assert (report.reason, report.details) == ("abuse", "rude")


def test_staff_queue_pages_and_dismisses_reports(client: Client) -> None:
    """Staff see open reports, and a dismissed one leaves the queue."""
    report = PostReportFactory.create()
    handled = PostReportFactory.create()
    client.force_login(UserFactory.create(staff=True))
    queue = reverse("forum:reports")
    assert client.get(queue).status_code == 200
    assert client.get(queue, {"page": "not-a-number"}).status_code == 200
    response = client.post(reverse("forum:report_dismiss", args=[report.pk]))
    assert response.status_code == 302
    assert response["Location"] == queue
    report.refresh_from_db()
    assert report.resolved_at is not None
    assert report.resolved_by is not None
    handled.refresh_from_db()
    assert handled.resolved_at is None


def test_dismiss_only_accepts_post(client: Client) -> None:
    """A GET to the dismiss URL is not allowed."""
    report = PostReportFactory.create()
    client.force_login(UserFactory.create(staff=True))
    assert (
        client.get(reverse("forum:report_dismiss", args=[report.pk])).status_code == 405
    )
