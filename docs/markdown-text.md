# Member-written Markdown

Text that members write (forum posts, and later comments) is rendered by `core.services.markdown_text.render_markdown`, exposed to templates as the `markdown_body` filter from `{% load markdown_text %}`.

It is a deliberately small subset, written without a third-party parser so there is nothing to keep patched:

- Every character of the input is HTML-escaped first. Raw HTML never reaches the page, so the strict CSP is never at risk.
- Supported: paragraphs, `**bold**`, `*italic*` or `_italic_`, `` `inline code` ``, fenced code blocks, `-` bullet lists, `1.` numbered lists, `>` quotes, and `[text](https://…)` links.
- Links must start with `http://` or `https://`; `javascript:` and `data:` links stay plain text. Anchors carry `rel="nofollow ugc noopener noreferrer"`.
- Not supported: headings, images, tables, nested lists and HTML. They show as typed.

Use the filter for any member text shown as rich text; never mark member text safe yourself.
