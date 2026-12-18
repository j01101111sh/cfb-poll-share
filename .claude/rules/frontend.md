---
paths:
  - "**/templates/**"
  - "frontend/**"
  - "e2e/**"
---

# Frontend, Templates & Browser Tests

- TypeScript 7.0 and Tailwind bundle into `static/dist/` at Docker build time; Node is not present at runtime.
- Commands: `npm run typecheck`, `npm run build`, or `scripts/check.sh --frontend`.
- CSP is strict: no inline `<script>` tags or `style` attributes. Use the CSP nonce only when unavoidable.
- Interactive targets must be at least 44x44 px, and pages must work at 360 px wide. Check new pages at 360 px (see `docs/accessibility-qa.md`).
- Browser tests in `e2e/` are run by the `e2e` CI job, not `pytest` (see `docs/e2e.md`).
