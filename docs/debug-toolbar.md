# Debug toolbar

[django-debug-toolbar](https://django-debug-toolbar.readthedocs.io/) shows a
tab on the right edge of each page. Open it for the page's SQL queries
(duplicates and similar ones are marked), timings, templates, cache calls,
settings and headers.

It is on by default under the development settings (`config.settings.dev`) and
never installed under the test or production settings. The package is in the
`devserver` dependency group, which the `dev` group includes, so the release
image does not contain it.

## Where it works

| Setup | What to do |
| --- | --- |
| Local `runserver` | `uv sync` |
| Dev container, Codespaces | Rebuild the container, or run `uv sync` and restart the app. |
| Compose dev stack | Rebuild once: `docker compose -f compose.yaml -f compose.dev.yaml up --build` |

## Turning it off

Set `DEBUG_TOOLBAR=false` and restart: in `.env` for a local server or the
Compose dev stack, or in the shell that runs `cfbup` in a dev container. Do this
before running the [end-to-end tests](e2e.md) against a local development
server, so the toolbar is not part of the pages they check, and when timing a
page, because collecting the panels adds to each request.

## Who can see it

Every client of a development server, whatever its address, because requests
through Docker or a forwarded port do not come from `127.0.0.1`. The toolbar
shows queries with their parameters and recent requests with their form data,
which can include passwords. The development settings are for your own machine:
do not expose such a server to anyone else. Compose publishes port 8000 on
every interface, so this includes others on your network.

## Limits

- The panels do not load before the first admin exists, because every address,
  theirs included, redirects to `/setup/`.
- The [Content Security Policy](csp.md) is unchanged. The toolbar's files are
  served by the app and its script tags carry the request's nonce.
