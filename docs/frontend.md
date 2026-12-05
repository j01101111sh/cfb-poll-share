# Frontend build

TypeScript and Tailwind sources live in `frontend/src/`. Vite bundles them into
hashed files under `static/dist/`, with a `manifest.json` that Django reads to
link the right files. Nothing needs Node at runtime. The decision is recorded
in [ADR 0001](adr/0001-frontend-build-with-vite.md).

## Commands

Use the Node version in `.nvmrc` (Node 22.12 or later also works).

| Command | What it does |
| --- | --- |
| `npm ci` | Install the exact versions in `package-lock.json` |
| `npm run typecheck` | Type-check with `tsc --noEmit` (strict) |
| `npm run build` | Build `static/dist/` for production |
| `npm run dev` | Rebuild `static/dist/` whenever a source changes |

`npm run build` does not type-check, because TypeScript 7.0 has no API a
bundler can call. Run both commands before you push; CI runs both.

`static/dist/` is ignored by git. Run `npm run build` once before you start the
Django server, or pages that load the bundle raise `FrontendManifestError`.

## Using the bundle in templates

```django
{% load frontend %}
<head>
  {% frontend_entry "frontend/src/styles/main.css" %}
  {% frontend_entry "frontend/src/main.ts" %}
</head>
```

`frontend_entry` renders `<link rel="stylesheet">`, `<link rel="modulepreload">`
and `<script type="module" src>` tags for an entry and the chunks it imports.
`frontend_asset` returns the URL of one built file, such as an image imported
by the bundle.

To add an entry point, add its path to `entries` in `vite.config.ts`.

## Rules

- Pages are served with a strict CSP (see [csp.md](csp.md)). No inline
  `<script>`, `<style>` or `style` attributes in templates or
  output. The build fails if CSS contains a `data:` URL or a script uses `eval`
  or `new Function`.
- Tailwind generates only classes it finds in `*/templates/**/*.html`,
  `templates/**/*.html` and `frontend/src/**/*.ts`. Build class names from
  whole strings, never by joining fragments.

## Base layout and UI partials

Every page extends `core/templates/base.html`:

```django
{% extends "base.html" %}
{% block title %}Team stats · {{ site_name }}{% endblock %}
{% block content %}…{% endblock %}
```

It provides the skip link, the header (site name, primary nav, and a menu
button that opens the nav drawer below the `md` breakpoint), the toast region,
`<main id="main">` and the footer. Other blocks: `head`, `header_actions`,
`footer`. The display name comes from the `SITE_NAME` setting.

Primary nav links come from `PRIMARY_NAV` in `core/services/navigation.py`. An
entry whose URL name does not resolve yet is hidden, so a section appears as
soon as its page uses that URL name.

Reusable partials live in `core/templates/ui/`. Include one with its
`#partial` name and the variables documented at the top of its file:

| Partial | Use |
| --- | --- |
| `ui/data_table.html#data_table` | A `Table` from `core.services.tables.build_table()`; scrolls sideways in its own region, keeps frozen columns in view, tucks secondary columns into a row drawer, and shows the empty state when there are no rows. `#data_table_rows` renders only the body rows. See [Mobile table pattern](#mobile-table-pattern). |
| `ui/pagination.html#pagination` | Previous and next links for a `Page` (`page_obj`), keeping other query parameters. |
| `ui/filter_bar.html#filter_bar` | A GET form of filters (`filter_form`) with Apply and Reset. |
| `ui/drawer.html#drawer` | An off-canvas drawer built on the `popover` attribute, so it needs no script. |
| `ui/toast.html#toasts` | Django messages as toasts. Already in the base layout; `#toast` renders one message. |
| `ui/empty_state.html#empty_state` | A placeholder for content with nothing in it yet. |

```django
{% include "ui/data_table.html#data_table" with table=table %}
```

### Mobile table pattern

Describe the columns with `Column` and pass a unique `table_id`:

```python
build_table(
    caption="Team stats",
    table_id="team-stats",
    columns=(
        Column(label="Rank", numeric=True, frozen=True),
        Column(label="Team", frozen=True, sort_href="?sort=team"),
        Column(label="Points per game", numeric=True),
        Column(label="Conference", secondary=True),
    ),
    rows=rows,
)
```

- `frozen`: at most two leading columns (rank, then name) stay put while the
  rest scrolls sideways. They have fixed widths (`w-12` and `w-40`) so the
  second can stick right after the first.
- `secondary`: the column leaves the row and appears, with its label, in a
  drawer row. The toggle button (44×44 px, `aria-expanded`, `aria-controls`)
  sits in the last frozen cell. Without JavaScript the buttons are hidden and
  every drawer is shown. `frontend/src/table-drawers.ts` handles the clicks.
- `sort_href` and `sort_direction`: the heading becomes a plain link (at
  least 44×44 px) and carries `aria-sort`. The view builds the URLs.

### Design tokens

Tokens are defined in `@theme` in `frontend/src/styles/main.css`. Use the
semantic colour utilities (`bg-surface`, `text-ink`, `text-ink-muted`,
`border-line`, `bg-brand`, `text-danger` and so on) rather than raw palette
colours: dark mode swaps their values, so pages need no `dark:` classes.
`min-h-tap`, `min-w-tap` and `size-tap` give the 44 px minimum tap size, and
`.btn`, `.btn-primary`, `.btn-secondary` and `.btn-icon` already include it.
Every focusable element gets the same visible focus ring.

### UI kit

Staff can open `/ui-kit/` (sign in at `/admin/` first) to see every partial
with sample data. Check layout changes there at 360, 768 and 1280 px wide.
Everyone else gets a 404.

## Partial updates with htmx

htmx 4.0.2 is bundled into `main.ts` (ADR 0004). Its config is the
`<meta name="htmx-config">` in `base.html`, with indicator CSS off. Views that
swap regions extend `core.views.htmx_partial.HtmxTemplateView`, which renders
`<template>#<partial_name>` for `HX-Request-Type: partial` and sets
`Vary: HX-Request-Type`. The build fails if the `main` bundle passes 20 KB
gzipped, and a test fails on `hx-on:*`, `js:` values or trigger filters in any
template. The operations dashboard (`docs/operations-dashboard.md`) is the
first user.

The header search box (`docs/search.md`) is the second user, and the team
leaderboard (`docs/leaderboards.md`) the third.
