"""A small, safe Markdown renderer for member-written text (forum posts).

Member text is untrusted and the CSP is strict, so this renderer never passes
raw HTML through. Every character is HTML-escaped first, and only the few
constructs below are turned into tags, built by this module and never copied
from the input:

* paragraphs (a blank line between them; a single newline is a line break)
* ``**bold**``, ``*italic*`` or ``_italic_``, and ```inline code```
* ``[text](https://example.com)`` links (only ``http`` and ``https``)
* ``- item`` and ``* item`` lists, ``1. item`` numbered lists
* ``> quote`` blocks and fenced code blocks (three backticks)

There are no headings, images, tables or nested lists: they would add layout
and tracking risks the forum does not need. Unsupported syntax shows as text.
"""

import re

from django.utils.html import escape
from django.utils.safestring import SafeString, mark_safe

# Link text may not hold brackets and the URL may not hold spaces or ")". The
# patterns run on already-escaped text, so a quote or "<" can never appear in a
# URL and break out of the attribute.
_LINK = re.compile(r"\[([^\[\]\n]+)\]\((https?://[^\s()]+)\)")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_ITALIC_STAR = re.compile(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])")
_ITALIC_UNDERSCORE = re.compile(r"(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])")
_CODE_SPAN = re.compile(r"(`[^`\n]+`)")
_BULLET = re.compile(r"^[-*] +(.*)$")
_NUMBERED = re.compile(r"^\d{1,3}[.)] +(.*)$")
_QUOTE = re.compile(r"^> ?(.*)$")
_FENCE = "```"


def _link(match: re.Match[str]) -> str:
    """Return an anchor for one matched link; ``nofollow`` and ``ugc`` for SEO."""
    return (
        f'<a href="{match.group(2)}" rel="nofollow ugc noopener noreferrer">'
        f"{match.group(1)}</a>"
    )


def _inline_text(text: str) -> str:
    """Return ``text`` (outside code spans) escaped, with emphasis and links."""
    html = escape(text)
    html = _LINK.sub(_link, html)
    html = _BOLD.sub(r"<strong>\1</strong>", html)
    html = _ITALIC_STAR.sub(r"<em>\1</em>", html)
    return _ITALIC_UNDERSCORE.sub(r"<em>\1</em>", html)


def _inline(text: str) -> str:
    """Render one line of inline Markdown; code spans are left unformatted."""
    parts = _CODE_SPAN.split(text)
    out: list[str] = []
    for part in parts:
        if len(part) > 2 and part.startswith("`") and part.endswith("`"):
            out.append(f"<code>{escape(part[1:-1])}</code>")
        else:
            out.append(_inline_text(part))
    return "".join(out)


def _paragraph(lines: list[str]) -> str:
    """Return a ``<p>`` for ``lines``, with a line break between them."""
    return "<p>" + "<br>".join(_inline(line) for line in lines) + "</p>"


def _list(tag: str, items: list[str]) -> str:
    """Return a list element holding one ``<li>`` per item."""
    body = "".join(f"<li>{_inline(item)}</li>" for item in items)
    return f"<{tag}>{body}</{tag}>"


def render_markdown(text: str) -> SafeString:
    """Return ``text`` as safe HTML.

    The result is marked safe because it is built only from escaped text and
    the fixed tags above; see the module docstring for what is supported.
    """
    blocks: list[str] = []
    paragraph: list[str] = []
    quote: list[str] = []
    list_tag = ""
    items: list[str] = []
    code: list[str] | None = None

    def flush() -> None:
        """Close whatever paragraph, quote or list is open."""
        nonlocal list_tag, items
        if paragraph:
            blocks.append(_paragraph(paragraph))
            paragraph.clear()
        if quote:
            blocks.append(f"<blockquote>{_paragraph(quote)}</blockquote>")
            quote.clear()
        if items:
            blocks.append(_list(list_tag, items))
            items = []
            list_tag = ""

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.rstrip()
        if code is not None:
            if line.strip() == _FENCE:
                blocks.append(f"<pre><code>{escape(chr(10).join(code))}</code></pre>")
                code = None
            else:
                code.append(raw)
            continue
        if line.strip().startswith(_FENCE):
            flush()
            code = []
            continue
        if not line.strip():
            flush()
            continue
        if match := _QUOTE.match(line):
            if paragraph or items:
                flush()
            quote.append(match.group(1))
            continue
        for tag, pattern in (("ul", _BULLET), ("ol", _NUMBERED)):
            if match := pattern.match(line):
                if list_tag != tag or paragraph or quote:
                    flush()
                list_tag = tag
                items.append(match.group(1))
                break
        else:
            if quote or items:
                flush()
            paragraph.append(line)
    if code is not None:
        # An unclosed fence still ends the text; show what was typed.
        blocks.append(f"<pre><code>{escape(chr(10).join(code))}</code></pre>")
    flush()
    return mark_safe("".join(blocks))  # nosec B703 B308  # built from escaped text only
