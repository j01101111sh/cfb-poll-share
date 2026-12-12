"""Tests for the safe Markdown renderer and its template filter."""

import pytest
from django.template import Context, Template

from core.services.markdown_text import render_markdown


def test_plain_text_becomes_a_paragraph() -> None:
    """A line of text is wrapped in a paragraph."""
    assert render_markdown("Go team") == "<p>Go team</p>"


def test_blank_line_splits_paragraphs_and_newline_breaks() -> None:
    """A blank line starts a new paragraph; a single newline is a line break."""
    assert render_markdown("one\ntwo\n\nthree") == "<p>one<br>two</p><p>three</p>"


@pytest.mark.parametrize(
    "payload",
    [
        "<script>alert(1)</script>",
        '<img src=x onerror="alert(1)">',
        "<b onclick='x'>hi</b>",
        "[x](javascript:alert(1))",
        "[x](data:text/html;base64,AAAA)",
    ],
)
def test_html_and_unsafe_links_never_pass_through(payload: str) -> None:
    """Raw tags are escaped and only http(s) links become anchors."""
    html = render_markdown(payload)
    assert "<script" not in html
    assert "<img" not in html
    assert "<b " not in html
    assert 'href="javascript' not in html
    assert 'href="data' not in html


def test_link_attribute_cannot_be_broken_out_of() -> None:
    """A quote in a URL is escaped, so no attribute can be injected."""
    html = render_markdown('[x](https://a.test/"onmouseover="alert(1))')
    assert 'onmouseover="' not in html


def test_http_links_get_nofollow() -> None:
    """A normal link is rendered with a safe rel."""
    html = render_markdown("see [AP](https://example.com/a?b=1&c=2)")
    assert (
        '<a href="https://example.com/a?b=1&amp;c=2" '
        'rel="nofollow ugc noopener noreferrer">AP</a>' in html
    )


def test_emphasis_and_code() -> None:
    """Bold, italic and code spans render; code is not formatted inside."""
    html = render_markdown("**bold** *it* _it2_ `a **b**`")
    assert "<strong>bold</strong>" in html
    assert "<em>it</em>" in html
    assert "<em>it2</em>" in html
    assert "<code>a **b**</code>" in html


def test_lists_and_quotes() -> None:
    """Bullets, numbers and quotes become their elements."""
    html = render_markdown("- a\n- b\n\n1. x\n2. y\n\n> quoted <i>")
    assert "<ul><li>a</li><li>b</li></ul>" in html
    assert "<ol><li>x</li><li>y</li></ol>" in html
    assert "<blockquote><p>quoted &lt;i&gt;</p></blockquote>" in html


def test_fenced_code_is_escaped_and_unclosed_fence_ends() -> None:
    """Fenced code keeps its text verbatim, escaped, even when never closed."""
    assert render_markdown("```\n<a>\n```") == "<pre><code>&lt;a&gt;</code></pre>"
    assert render_markdown("```\nx") == "<pre><code>x</code></pre>"


def test_filter_renders_in_a_template() -> None:
    """``markdown_body`` is usable from templates and is not double-escaped."""
    template = Template("{% load markdown_text %}{{ body|markdown_body }}")
    out = template.render(Context({"body": "**hi** <u>"}))
    assert out == "<p><strong>hi</strong> &lt;u&gt;</p>"
