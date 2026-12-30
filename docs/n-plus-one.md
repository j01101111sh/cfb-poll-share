# N+1 queries

[django-zeal](https://github.com/taobojlen/django-zeal) watches for a lazy query
that runs once per row. It is in the `devserver` dependency group, so the release
image does not contain it.

## In tests

A test fails with `NPlusOneError` when one call into the application (a service, a
request, a management command or a task) runs the same lazy query twice from the
same line. Calling a service twice, or looping in the test itself, is fine. The
checker is `core/tests/support/n_plus_one.py`.

## In development

The development server logs a `UserWarning` for a repeated query in a page or a
task, and carries on. It uses zeal's own counting, so it also shows the intended
queries that the tests allow. A Compose dev stack needs one rebuild:
`docker compose -f compose.yaml -f compose.dev.yaml up --build`.

## Reading a finding

```
N+1 detected on rankings.RankingConfig.components at
rankings/services/builder.py:310 in save_ranking
```

- `rankings.RankingConfig.components`: the relation that was loaded again. A
  name ending in `get()` means `.get()`, `get_or_create` or `update_or_create`
  ran in a loop.
- `builder.py:310`: the line of this project that caused the query. For a query
  from Django's own code, such as the admin, it is the nearest project frame,
  often a middleware.

Usual fixes are `select_related` or `prefetch_related` for a relation, fetching
all rows once into a dictionary for `get()`, and `bulk_create` for writes.

## Ignoring a false positive

When the repeat is intended, add it to `ALLOWED` in
`core/tests/support/n_plus_one.py`, keyed by the query text and
`path::function`, with the reason. To silence a warning on a development server
as well, wrap the code in `zeal.zeal_ignore()`; do not do this in code that runs
in production, which lacks zeal.

## What it misses

- Rows loaded one at a time (`.first()`, `.get()`, `[0]`) are exempt, so lazy
  loads from them are not reported.
- `.filter(...)` in a loop is not reported.
- Nothing under `core/services/dev_community/` (demo data) is reported in tests.

The query-count tests in [performance.md](performance.md) still cover the main
list pages.

## Why the tests do not watch the SQL too

A check that failed on any `SELECT` run twice from one line in one call was
tried once (#890). It flagged about 200 places, most of them intended: one row
lock per pick, one query per item of a short fixed list, or a sync run once per
season. An allowlist that long would hide the real cases, so it is not part of
the tests. When a page or service lists rows, give it a query-count test that
adds rows and expects the same count.
