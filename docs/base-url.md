# Base URL, hosts and proxies

`APP_BASE_URL` is the address people type to reach the site. It is the one
setting that changes between a laptop, a home network, Tailscale and a public
reverse proxy. Django's host, CSRF, cookie and proxy settings all follow from
it in `config/base_url.py`, so none of them are set by hand.

| Variable              | Default                 | Purpose                                                                        |
| --------------------- | ----------------------- | ------------------------------------------------------------------------------ |
| `APP_BASE_URL`        | `http://localhost:8000` | Scheme, host and port of the site. Required in production.                    |
| `EXTRA_ALLOWED_HOSTS` | empty                   | Other names or IPs that reach the same server, comma-separated.                |
| `TRUST_PROXY_HEADERS` | `true`                  | With an `https` base URL, trust `X-Forwarded-Proto` from the reverse proxy.    |
| `SECURE_HSTS_SECONDS` | `0`                     | HSTS max-age. Off unless set, and only allowed with an `https` base URL.       |

## What is derived

- `ALLOWED_HOSTS`: the base URL's host, each extra host, and `127.0.0.1`,
  which the image's `HEALTHCHECK` requests. (`/healthz` and `/readyz` skip
  host validation anyway; see [health.md](health.md).)
- `CSRF_TRUSTED_ORIGINS`: the base origin, plus one origin per extra host with
  the base URL's scheme. An extra host without a port takes the base URL's
  port, because it names the same server; `cfb.lan:8080` keeps its own. The
  default port (80 or 443) is left out, as browsers leave it out of `Origin`.
- With an `https` base URL: `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE`
  are on, and `SECURE_PROXY_SSL_HEADER` is `("HTTP_X_FORWARDED_PROTO", "https")`
  unless `TRUST_PROXY_HEADERS=false`.
- With an `http` base URL: no secure cookies, no proxy header and no HSTS, so
  logging in works on `localhost` and on a LAN IP.

## Examples

| Setup                     | `APP_BASE_URL`                | Notes                                                                 |
| ------------------------- | ----------------------------- | --------------------------------------------------------------------- |
| Laptop                    | `http://localhost:8000`       | The default.                                                          |
| Home network              | `http://192.168.1.20:8000`    | Add `EXTRA_ALLOWED_HOSTS=nas.local` to also use the machine's name.   |
| Tailscale (`tailscale serve`) | `https://cfb.example.ts.net` | Tailscale terminates TLS and sets `X-Forwarded-Proto`.             |
| Caddy, nginx or Traefik   | `https://stats.example.com`   | The proxy must overwrite `X-Forwarded-Proto` (see below).             |

Mixing schemes does not work: with an `https` base URL the cookies are
secure, so a browser on `http://192.168.1.20:8000` cannot log in. Use one
scheme for every address, or reach the LAN address through the proxy too.

## Behind a reverse proxy

Behind a proxy the app sees plain HTTP, and learns that the browser used HTTPS
from `X-Forwarded-Proto`. That is only safe when the proxy **replaces** any
`X-Forwarded-Proto` the client sent; otherwise anyone can claim HTTPS.

- Caddy's `reverse_proxy` sets it correctly by default.
- nginx: `proxy_set_header X-Forwarded-Proto $scheme;` and
  `proxy_set_header Host $host;`.
- Traefik sets it by default for its own entry points.

If the app terminates TLS itself with no proxy in front, set
`TRUST_PROXY_HEADERS=false`.

## HSTS

HSTS tells browsers to refuse plain HTTP for the host for `SECURE_HSTS_SECONDS`
seconds. It is hard to take back once browsers have seen it, so it stays off
until you set it, and startup fails if you set it with an `http` base URL.
Start small (for example `3600`) and raise it once HTTPS is known to work.

## Invalid values

Startup stops with a message that names the variable and the reason, for
example `APP_BASE_URL is invalid: it must not include a path`. The base URL
must be `http` or `https`, name a host, and carry no user name, password,
path, query or fragment. Extra hosts must be a bare host name or IP with an
optional port; URLs and wildcards are rejected.

## Out of scope for v1: sub-paths

Hosting under a sub-path, such as `https://example.com/cfb/`, is not
supported. Serve the site at the root of its own host name (a subdomain such
as `cfb.example.com` works). An `APP_BASE_URL` with a path fails at startup.
