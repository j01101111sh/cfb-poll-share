# 0004. Partial page updates with htmx 4, charts with Chart.js

- Status: Accepted
- Date: 2026-12-03
- Issue: #113 (E1-10)
- Deciders: `j01101111sh`

## Context

Leaderboards and other tables need sort, filter and paginate without a full
page reload (E6-03, E7-04, E11-02). The operations dashboard refreshes its
panels by partial swaps (E12-01). Model scorecards and team profiles need line
charts (E10-02, E11-02).

Constraints:

- The CSP (E3-03, [csp.md](../csp.md)) allows scripts and styles from
  `'self'` plus a nonce. There is no `'unsafe-eval'`, no `'unsafe-inline'`, no
  `data:` and no third-party host, so a library must be bundled by Vite
  ([ADR 0001](0001-frontend-build-with-vite.md)), must not evaluate strings as
  code, and must not write `style` attributes or `<style>` elements. Setting
  `element.style.x` from script is fine; the CSP does not cover it.
- The ADR 0001 build guard fails the build on `eval(`, `new Function(` and
  `data:` URLs in CSS.
- TypeScript 7.0 is type-check only (`tsc --noEmit`, strict). A library
  should ship its own types.
- Django 6 [template partials](https://docs.djangoproject.com/en/6.1/ref/templates/language/#template-partials)
  let a view render one named fragment of a page template (`"page.html#results"`).
  The base layout already defines `#data_table_rows` for this.
- Mobile first: pages work at 360 px and every target is at least 44 px. The
  base layout uses no script for navigation (native `popover`).
- Links and forms must keep working without JavaScript.

## Options considered

### Partial updates

#### htmx 4.0 with template partials

[htmx 4.0.0](https://four.htmx.org/announcements/2026-08-28-htmx-4.0.0-is-released)
was released on 2026-08-28; 4.0.2 is current. The project keeps 2.x as the npm
`latest` tag until early 2027 only so that unversioned CDN links don't jump a
major version; 4.0 is on the `next` tag.

- Pro: declarative attributes cover everything the plan needs: boosted links
  and GET forms, `hx-push-url` history, debounced `input` triggers for the
  ranking builder, and `every 30s` polling for the ops dashboard.
- Pro: built for this CSP. Indicator CSS is a constructable stylesheet rather
  than a `<style>` element, and config is read from
  `<meta name="htmx-config">`, so no inline script is needed. The only code
  paths that evaluate strings are `hx-on:*`, `js:`/`javascript:` values and
  trigger filters ([security best practices](https://four.htmx.org/docs/security/best-practices)).
  We don't use them, and the CSP would block them anyway.
- Pro: ships types (`dist/htmx.d.ts`) that pass our strict `tsc`.
- Pro: about 13 KB gzipped. It adds a request header (`HX-Request-Type:
  partial|full`) that tells a view exactly when to render a fragment.
- Con: a third-party runtime dependency whose 4.x line is three months old.
- Con: its Function-constructor path is spelled so that the ADR 0001 guard
  regex doesn't see it. The guard stays useful for everything else, and a
  template test (below) keeps the evaluating features out of our markup.

#### htmx 2.0.11

- Pro: the npm `latest` tag, supported indefinitely.
- Con: its bundle contains `eval(` and `new Function(`, so the ADR 0001 guard
  fails the build unless we weaken it.
- Con: it injects a `<style>` element for indicators unless configured not
  to, and 4.x is where CSP work is happening.

#### A small in-house TypeScript fetch-and-swap helper

About 100 lines: intercept clicks on links and submits of GET forms inside a
marked region, `fetch` with a header, replace the region, `pushState`, and
re-fetch on `popstate`.

- Pro: no dependency, about 1 KB, and nothing evaluates strings.
- Con: we would own history restore, request races, focus management,
  `aria-busy`, debouncing and polling. The ranking builder and ops dashboard
  would grow it into a worse htmx.
- Con: the repo has no JavaScript unit test runner yet, so it would be tested
  only end to end (E13-04).

### Charts

Each candidate drew the same three-series line chart, was built with Vite 8
under the ADR 0001 options, and was loaded at 360 px with this site's CSP in
Chromium, with the pointer moved over the chart to open its tooltip.

| Library | Version | Gzipped (tree-shaken line chart) | CSP violations | Types | Notes |
| --- | --- | --- | --- | --- | --- |
| [Chart.js](https://www.chartjs.org/) | 4.6.2 | 56 KB | None | Bundled | Canvas; active (4.6.2 released 2026-11-23) |
| uPlot | 1.6.32 | 22 KB | None | Bundled | Smallest, but no release since 2025-03 and a bare legend and tooltip |
| Frappe Charts | 2.3.0 | 28 KB | None | None | SVG; three releases in one day in 2026-11 |
| Apache ECharts | 6.1.0 | 176 KB | Tooltip writes a `style` attribute | Bundled | Too large |
| Observable Plot | 0.6.19 | 92 KB | Writes a `<style>` element | Bundled | |
| ApexCharts | 8.10.0 | 282 KB | Writes a `<style>` element | Bundled | Too large |

## Decision

**Partial updates:** use htmx 4.0, pinned to an exact version (`4.0.2` today),
bundled by Vite. Views render a template partial when htmx asks for part of a
page, and the full page otherwise.

**Charts:** use Chart.js 4, tree-shaken to the components a chart needs and
loaded only by pages that draw charts.

**Budgets (gzipped):** htmx and our own code in the every-page bundle stay
under 20 KB. Each chart entry (Chart.js plus our chart code) stays under
65 KB.

## Consequences

The first issue that needs each library adds it (E6-03 for htmx, E10-02 or
E11-02 for Chart.js, whichever comes first) and builds the shared pieces
below, following these rules.

Views and templates:

- A swappable region is one element with an `id` that is also a template
  partial, carrying `hx-target:inherited="#<id>"`,
  `hx-swap:inherited="outerHTML"`, `hx-push-url:inherited="true"` and
  `hx-boost:inherited="true"`. Links and GET forms inside it stay plain HTML
  (`href`, `action`), so they work without JavaScript and need no `hx-get`.
  The existing `#pagination` and `#filter_bar` partials work unchanged.
- The view renders `"<template>#<partial>"` when the `HX-Request-Type` header
  is `partial`, and the whole page otherwise, including htmx's history
  restore, which asks for `full`. This goes in one shared class-based view
  mixin, not in each view.
- Every response from such a view sends `Vary: HX-Request-Type`. Without it the
  browser cache served the fragment as a whole page when the prototype went
  Back.
- Templates never use `hx-on:*`, `js:` or `javascript:` values in `hx-vals` or
  `hx-headers`, or `[...]` trigger filters. A test scans every template and
  fails on them.
- htmx config goes in one `<meta name="htmx-config">` in `base.html`, with
  `includeIndicatorCSS` set to `false`. Loading state is styled with Tailwind
  (`.htmx-request` variants) and announced with `aria-busy`, so all CSS stays in
  our bundle.

Charts:

- The view passes chart data with `json_script`. A `<script type="application/json">`
  data block is not executed, so the CSP allows it. The script finds each
  `<canvas data-chart="<data-id>">` and draws it from that block, and redraws
  charts that arrive in a swapped partial through `htmx.onLoad`.
- Register only the Chart.js controllers, elements, scales and plugins a chart
  uses. Never import `chart.js/auto`.
- Every chart has `role="img"`, an `aria-label` and the same numbers in an
  accessible table (E10-02 requires this). Legends go below the chart at
  360 px, and nothing is available only on hover.
- Series colours come from the design tokens (read with `getComputedStyle`), so
  dark mode works. Animation is off when `prefers-reduced-motion` is set.
- Simple bars, such as the percentile bars on team profiles (E11-02), don't
  need Chart.js. A width can't come from a `style` attribute, so use
  `<meter>`, an SVG `width` attribute or a fixed set of width classes.

Build:

- The build checks the budgets above and fails when a chunk goes over, in the
  same Vite plugin as the CSP guard. The issue that adds each library adds its
  check.
- Bump htmx and Chart.js deliberately, re-running the CSP check
  (`proto-check.cjs` from the spike evidence until E13-04's E2E suite exists).

## Validation

The prototype ran in this repo at `78509a0` with the real CSP middleware,
`config/csp.py` and the base layout, in Chromium at 360 px:

- Sorting fetched only `#results` (`HX-Request-Type: partial`), updated the
  URL, and left the rest of the page (including a marker set on the heading)
  untouched. Pagination links in the unchanged `#pagination` partial were
  boosted the same way.
- Back restored the previous sort with a `full` request and redrew the chart.
- The chart rendered and showed its tooltip.
- No CSP violations and no console errors across the whole run, including
  htmx's adopted indicator stylesheet.
- With JavaScript off, the same links sorted the table with full page loads.
- `npm run typecheck` and `npm run build` passed, with the ADR 0001 guard on.
- htmx 4.0.2 is 13.4 KB gzipped. The prototype's chart entry with htmx was
  69 KB gzipped, and Chart.js alone was 56 KB.

Evidence is in the project files at `spikes/e1-10-partials-charts/`: the
prototype as a diff against `78509a0`, the Playwright check, the chart survey
and a 360 px screenshot.
