"""Tests for the reusable template partials in ``core/templates/ui/``."""

import re

from django.contrib.messages import constants
from django.contrib.messages.storage.base import Message
from django.core.paginator import Paginator
from django.http import HttpRequest
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import RequestFactory

from core.forms.ui_kit_filters import UiKitFilterForm
from core.services.tables import Column, build_table
from core.tests.support.layout import squash


def render(source: str, context: dict[str, object]) -> str:
    """Render template ``source`` with ``context``."""
    return squash(Template(source).render(Context(context)))


def squash_render(
    name: str, context: dict[str, object], request: HttpRequest | None = None
) -> str:
    """Render template ``name`` and squash its whitespace."""
    return squash(render_to_string(name, context, request=request))


def test_data_table_renders_headings_and_aligned_cells() -> None:
    """Numeric columns and cells are right-aligned; text ones are left-aligned."""
    table = build_table(
        caption="Teams",
        columns=(Column(label="Team"), Column(label="Wins", numeric=True)),
        rows=[("Ashford", 9)],
    )
    html = squash_render("ui/data_table.html#data_table", {"table": table})
    assert '<caption class="sr-only">Teams</caption>' in html
    assert 'role="region" aria-label="Teams" tabindex="0"' in html
    assert re.search(r'<th scope="col" class="[^"]*text-left[^"]*">Team</th>', html)
    assert re.search(r'<th scope="col" class="[^"]*text-right[^"]*">Wins</th>', html)
    assert re.search(r'<td class="[^"]*text-left[^"]*">Ashford</td>', html)
    assert re.search(r'<td class="[^"]*tabular-nums[^"]*">9</td>', html)


def test_data_table_shows_empty_state_without_rows() -> None:
    """A table with no rows renders its empty state instead of an empty grid."""
    table = build_table(
        caption="Teams",
        columns=(Column(label="Team"),),
        rows=[],
        empty_title="No teams",
        empty_message="Sync first.",
    )
    html = squash_render("ui/data_table.html#data_table", {"table": table})
    assert "<table" not in html
    assert "No teams" in html
    assert "Sync first." in html


def test_data_table_rows_partial_renders_only_rows() -> None:
    """The rows partial is addressable on its own for partial page updates."""
    table = build_table(
        caption="Teams", columns=(Column(label="Team"),), rows=[("A",), ("B",)]
    )
    html = squash_render("ui/data_table.html#data_table_rows", {"table": table})
    assert html.count("<tr") == 2
    assert "<table" not in html


def test_pagination_keeps_other_query_parameters(rf: RequestFactory) -> None:
    """Page links change ``page`` and keep the filters already applied."""
    request = rf.get("/teams/", {"q": "owls", "page": "2"})
    page = Paginator(list(range(30)), 10).get_page(2)
    html = squash_render(
        "ui/pagination.html#pagination", {"page_obj": page}, request=request
    )
    assert 'href="?q=owls&amp;page=1" rel="prev"' in html
    assert 'href="?q=owls&amp;page=3" rel="next"' in html
    assert "Page 2 of 3" in html


def test_pagination_disables_missing_directions(rf: RequestFactory) -> None:
    """On the first page, Previous is shown but is not a link."""
    page = Paginator(list(range(30)), 10).get_page(1)
    html = squash_render(
        "ui/pagination.html#pagination", {"page_obj": page}, request=rf.get("/")
    )
    assert 'rel="prev"' not in html
    assert (
        '<span class="btn btn-secondary opacity-50" aria-hidden="true">Previous</span>'
        in html
    )


def test_pagination_hidden_for_a_single_page(rf: RequestFactory) -> None:
    """Nothing renders when everything fits on one page."""
    page = Paginator([1, 2], 10).get_page(1)
    html = squash_render(
        "ui/pagination.html#pagination", {"page_obj": page}, request=rf.get("/")
    )
    assert html == ""


def test_filter_bar_renders_fields_and_actions(rf: RequestFactory) -> None:
    """The filter bar is a GET form to the current page with Apply and Reset."""
    request = rf.get("/teams/", {"q": "owls"})
    form = UiKitFilterForm(request.GET, label_suffix="")
    html = squash_render(
        "ui/filter_bar.html#filter_bar", {"filter_form": form}, request=request
    )
    assert '<form method="get" action="/teams/"' in html
    assert '<label for="id_q">Search teams</label>' in html
    assert 'value="owls"' in html
    assert '<select name="conference"' in html
    assert '<button type="submit" class="btn btn-primary">Apply</button>' in html
    assert '<a href="/teams/" class="btn btn-secondary">Reset</a>' in html


def test_drawer_is_a_labelled_popover_with_close_button() -> None:
    """The drawer works without script: a popover with a hide button and its body."""
    html = render(
        '{% include "ui/drawer.html#drawer" with drawer_id="filters" '
        'drawer_title="Filters" drawer_side="right" '
        'drawer_body="ui/empty_state.html#empty_state" %}',
        {"empty_title": "Drawer body"},
    )
    assert re.search(
        r'<div id="filters" popover role="dialog" aria-labelledby="filters-title" '
        r'class="[^"]*right-0[^"]*"',
        html,
    )
    assert '<h2 id="filters-title"' in html
    assert (
        'popovertarget="filters" popovertargetaction="hide" aria-label="Close filters"'
        in html
    )
    assert "Drawer body" in html


def test_drawer_defaults_to_the_left() -> None:
    """Without ``drawer_side`` the drawer slides in from the left."""
    html = render(
        '{% include "ui/drawer.html#drawer" with drawer_id="d" drawer_title="D" '
        'drawer_body="ui/empty_state.html#empty_state" %}',
        {},
    )
    assert "left-0 right-auto border-r" in html


def test_toasts_render_each_message_with_its_level() -> None:
    """Each message is a toast with a level colour and a dismiss button."""
    messages = [
        Message(constants.SUCCESS, "Saved."),
        Message(constants.ERROR, "Failed."),
        Message(constants.INFO, "Note."),
    ]
    html = squash_render("ui/toast.html#toasts", {"messages": messages})
    assert 'role="status" aria-live="polite"' in html
    assert html.count("data-toast ") == 3
    assert html.count('data-toast-dismiss class="btn-icon hidden') == 3
    for level_class, text in (
        ("border-l-success", "Saved."),
        ("border-l-danger", "Failed."),
        ("border-l-info", "Note."),
    ):
        assert re.search(rf'class="[^"]*{level_class}"><p[^>]*>{text}</p>', html)


def test_toast_region_is_present_without_messages() -> None:
    """The live region always renders, so later updates are announced."""
    html = squash_render("ui/toast.html#toasts", {"messages": []})
    assert '<div id="toasts" role="status"' in html
    assert "data-toast " not in html


def test_empty_state_renders_optional_message_and_action() -> None:
    """The message and action link appear only when given."""
    full = squash_render(
        "ui/empty_state.html#empty_state",
        {
            "empty_title": "No picks",
            "empty_message": "Make a model first.",
            "empty_action_url": "/models/new/",
            "empty_action_label": "New model",
        },
    )
    assert "Make a model first." in full
    assert '<a href="/models/new/" class="btn btn-primary mt-2">New model</a>' in full
    bare = squash_render("ui/empty_state.html#empty_state", {"empty_title": "No picks"})
    assert "No picks" in bare
    assert "<a " not in bare
