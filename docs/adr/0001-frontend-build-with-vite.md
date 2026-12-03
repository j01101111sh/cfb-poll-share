# 0001. Build the frontend with Vite

- Status: Proposed
- Date: 2026-12-03
- Issue: #111 (E1-08)
- Deciders: `j01101111sh`

## Context

Pages are rendered by Django. The browser needs a small amount of TypeScript
and a Tailwind stylesheet, bundled into hashed files under `static/dist/` at
Docker build time so that nothing needs Node at runtime.

Constraints:

- TypeScript 7.0 ships without a programmatic API (one is expected in 7.1), so
  no bundler can call the compiler. The bundler only strips types, and
  `tsc --noEmit` (`npm run typecheck`) does the checking.
- The CSP planned in E3-03 allows scripts and styles from `'self'` plus a
  nonce, so the output must not need inline scripts, inline styles, `data:`
  URLs or `eval`.
- Django has to find the hashed file names without running Node, so the
  bundler must write a manifest.
- Tailwind CSS 4 is the CSS framework.

## Options considered

### Vite 8 with `@tailwindcss/vite`

Vite builds with Rolldown and strips types with Oxc. It writes a
[manifest](https://vite.dev/guide/backend-integration) designed for server
frameworks such as Django, and Tailwind publishes a first-party Vite plugin.

- Pro: manifest with entries, imports and CSS per chunk is built in, and its
  format is documented for backend integration.
- Pro: CSS and TypeScript share one pipeline, one config and one watch mode.
- Pro: code splitting and hashed asset names need no extra configuration.
- Con: more dependencies than esbuild alone (Vite, Rolldown, Lightning CSS).
- Con: its dev server injects a client script, so we do not use it; the
  watcher runs `vite build --watch` instead.

### esbuild with the Tailwind CLI

esbuild bundles TypeScript; the Tailwind CLI builds CSS separately.

- Pro: very few dependencies and a fast build.
- Con: no manifest. We would write one from esbuild's metafile and hash the
  Tailwind output ourselves, and keep both in sync.
- Con: two build tools, two watch processes and two configs.

## Decision

Use Vite 8 with `@tailwindcss/vite`, in build mode only. `vite.config.ts`
lists the entry points and writes hashed files plus `static/dist/manifest.json`.
The `frontend` template tags (`core/templatetags/frontend.py`) read the
manifest through `core/services/frontend_manifest.py`.

## Consequences

- New entry points are added to `entries` in `vite.config.ts` and loaded with
  `{% frontend_entry "<path>" %}`. Other built files use
  `{% frontend_asset "<path>" %}`.
- Type errors do not fail `npm run build`; CI runs `npm run typecheck`
  separately, and both must pass.
- The build refuses output that the CSP would block: assets are never inlined
  (`assetsInlineLimit: 0`), the modulepreload polyfill is off, and a plugin
  fails the build on `data:` URLs in CSS, `eval` or `new Function`.
- The Vite dev server and hot module replacement are not used. `npm run dev`
  rebuilds on change, and the manifest reader picks up the new file without a
  restart.
- E2-01 copies `static/dist/` from the Node stage into the image before
  `collectstatic`, and keeps `static/dist/manifest.json` in the runtime image.
- When TypeScript 7.1 ships an API, this decision can be revisited, but Vite
  does not need it.

## Validation

`npm run typecheck` and `npm run build` pass in CI. Tests in
`core/tests/test_frontend_manifest.py` and `core/tests/test_frontend_tags.py`
cover manifest resolution and assert that the tags render no inline code.
Adding `eval("1")` to `frontend/src/main.ts` fails the build.
