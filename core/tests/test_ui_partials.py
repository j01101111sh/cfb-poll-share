"""Tests for the reusable template partials in ``core/templates/ui/``."""

import re

import pytest
from django import forms
from django.contrib.messages import constants
from django.contrib.messages.storage.base import Message
from django.core.paginator import Paginator
from django.http import HttpRequest
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.utils.html import format_html

from core.forms.ui_kit_filters import UiKitFilterForm
from core.services.tables import Column, Table, build_table
from core.tests.support.layout import squash

pytestmark = pytest.mark.django_db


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


def _drawer_table() -> Table:
    """Return a table with two frozen columns and one secondary column."""
    return build_table(
        caption="Teams",
        columns=(
            Column(label="Rank", numeric=True, frozen=True),
            Column(label="Team", frozen=True, sort_href="?sort=team"),
            Column(
                label="Wins",
                numeric=True,
                sort_href="?sort=-wins",
                sort_direction="descending",
            ),
            Column(label="Conference", secondary=True),
        ),
        rows=[(1, "Ashford", 9, "East"), (2, "Bramble", 8, "West")],
        table_id="teams",
    )


def test_data_table_freezes_rank_and_name_with_opaque_backgrounds() -> None:
    """Frozen headings and cells are sticky, opaque and stacked above the rest."""
    html = squash_render("ui/data_table.html#data_table", {"table": _drawer_table()})
    frozen_headings = re.findall(
        r'<th scope="col"[^>]*class="bg-surface-muted[^"]*sticky z-30[^"]*"', html
    )
    assert len(frozen_headings) == 2
    assert re.search(r'<td class="[^"]*sticky z-10 bg-surface left-0[^"]*">', html)
    assert re.search(r'<td class="[^"]*sticky z-10 bg-surface left-12[^"]*">', html)


def test_data_table_moves_secondary_columns_into_a_drawer() -> None:
    """A secondary column leaves the row and appears in the drawer row."""
    html = squash_render("ui/data_table.html#data_table", {"table": _drawer_table()})
    assert html.count(">Conference</th>") == 0
    assert html.count('<tr id="teams-drawer-') == 2
    assert re.search(r"<dt[^>]*>Conference</dt><dd[^>]*>East</dd>", html)


def test_data_table_drawer_button_controls_its_row() -> None:
    """The toggle is a button with aria-expanded pointing at its drawer row."""
    html = squash_render("ui/data_table.html#data_table", {"table": _drawer_table()})
    button = re.search(r'<button type="button"[^>]*>', html)
    assert button
    tag = button.group(0)
    assert 'aria-expanded="false"' in tag
    assert 'aria-controls="teams-drawer-1"' in tag
    assert 'aria-label="Show details for Ashford"' in tag
    assert "btn-icon" in tag
    assert 'id="teams-drawer-1"' in html


def test_data_table_without_secondary_columns_has_no_drawer() -> None:
    """Tables with nothing to tuck away render no buttons or drawer rows."""
    table = build_table(
        caption="Teams", columns=(Column(label="Team"),), rows=[("Ashford",)]
    )
    html = squash_render("ui/data_table.html#data_table", {"table": table})
    assert "<button" not in html
    assert "drawer" not in html


def test_data_table_sort_headings_are_tap_sized_links() -> None:
    """Sortable headings are links at least 44 px tall and wide, with aria-sort."""
    html = squash_render("ui/data_table.html#data_table", {"table": _drawer_table()})
    assert re.search(
        r'<a href="\?sort=team" class="inline-flex min-h-tap min-w-tap[^"]*">', html
    )
    assert re.search(r'<th scope="col" aria-sort="descending"', html)
    assert "▼" in html


def test_drawer_toggle_needs_no_inline_script_or_style() -> None:
    """The strict CSP forbids inline script and style in the markup."""
    html = squash_render("ui/data_table.html#data_table", {"table": _drawer_table()})
    assert "<script" not in html
    assert "style=" not in html
    assert "onclick" not in html


def test_drawer_toggle_label_has_no_markup_when_the_cell_is_a_link() -> None:
    """A linked name must not leak its anchor tag into the button's aria-label."""
    table = build_table(
        caption="Teams",
        columns=[
            Column(label="Team", frozen=True),
            Column(label="Wins", secondary=True),
        ],
        rows=[(format_html('<a href="/teams/1/" class="link">{}</a>', "Ashford"), 9)],
        table_id="t",
    )
    html = squash_render("ui/data_table.html#data_table", {"table": table})
    assert 'aria-label="Show details for Ashford"' in html


def test_filter_bar_checkbox_sits_in_a_tap_sized_label() -> None:
    """A tick box filter wraps the input in its label so the whole row is the target."""

    class TickForm(forms.Form):
        """A filter form with one boolean field."""

        close_only = forms.BooleanField(required=False, label="Close games only")

    html = squash_render(
        "ui/filter_bar.html#filter_bar",
        {"filter_form": TickForm()},
        request=RequestFactory().get("/"),
    )
    assert '<label class="flex min-h-tap items-center gap-2"><input' in html
    assert "Close games only</label>" in html


def test_data_table_scroll_container_contains_absolute_children() -> None:
    """The scrolling wrapper is positioned, so ``sr-only`` text cannot escape it.

    Without ``relative`` an absolutely positioned screen-reader span inside a cell
    is placed against the page, outside the scroller's clip, and widens the whole
    page on a phone (found by the E13-04 browser tests on a ranking page).
    """
    table = build_table(
        caption="Teams",
        columns=(Column(label="Team"),),
        rows=[("Ashford",)],
    )
    html = squash_render("ui/data_table.html#data_table", {"table": table})
    wrapper = re.search(r'<div[^>]*role="region"[^>]*class="([^"]*)"', html)
    assert wrapper is not None
    classes = wrapper.group(1).split()
    assert "relative" in classes
    assert "overflow-x-auto" in classes
