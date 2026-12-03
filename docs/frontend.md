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
