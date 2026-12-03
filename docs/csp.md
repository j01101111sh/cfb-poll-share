# Content Security Policy

Every response is served with a strict `Content-Security-Policy` header, set by
Django's built-in `ContentSecurityPolicyMiddleware`. The policy lives in
[`config/csp.py`](../config/csp.py):

| Directive         | Sources                  | Why                                              |
| ----------------- | ------------------------ | ------------------------------------------------ |
| `default-src`     | `'self'`                 | Anything not listed below comes from this site   |
| `script-src`      | `'self'`, nonce          | Bundled scripts, plus a nonce when unavoidable   |
| `style-src`       | `'self'`, nonce          | Bundled CSS, plus a nonce when unavoidable       |
| `img-src`         | `'self'`                 | Team logos are cached locally (E5-04)            |
| `font-src`        | `'self'`                 | Fonts ship with the bundle                       |
| `connect-src`     | `'self'`                 | `fetch` only talks to this site                  |
| `object-src`      | `'none'`                 | No plugins                                       |
| `base-uri`        | `'none'`                 | An injected `<base>` cannot redirect links       |
| `form-action`     | `'self'`                 | Forms post only to this site                     |
| `frame-ancestors` | `'none'`                 | No other site can frame these pages              |

There is no `'unsafe-inline'`, `'unsafe-eval'`, `data:` or third-party host.
The frontend build refuses output that would need one (see
[frontend.md](frontend.md)).

## Writing templates

- Load scripts and styles with `{% frontend_entry %}`. Those tags emit only
  external `src` and `href`, which `'self'` allows without a nonce.
- Never write inline `<script>`, `<style>` or `style="..."` attributes.
- If an inline element is truly unavoidable, give it the per-request nonce:

  ```django
  <script {% csp_nonce_attr %}>…</script>
  ```

  `{{ csp_nonce }}` holds the bare value. Both come from the
  `django.template.context_processors.csp` context processor. A
  `style="..."` attribute can never take a nonce, so use a class instead.
- A view that genuinely needs a different policy can use Django's
  `@csp_override` decorator. Copy the base policy from
  `config.csp.content_security_policy()` and change only what it needs.

Django's own debug pages turn the policy off for themselves, so error pages in
development still render.

## Troubleshooting

Set `CSP_REPORT_ONLY=true` and restart. The same policy is then sent as
`Content-Security-Policy-Report-Only`: the browser logs each violation to its
developer console and blocks nothing. Turn it back off once the page is fixed.

The `/healthz` and `/readyz` probes and static files served by WhiteNoise
answer before the CSP middleware runs, so those responses have no CSP header.
None of them is a page.
