# CSV and JSON exports (E11-05)

Four pages offer a download of the data they show. Each export is a streaming
response: rows are encoded and sent as they are read, so a 10,000-row export
uses the same memory as a 10-row one.

| Export | URL | Rows |
| ------ | --- | ---- |
| Team leaderboard | `/leaderboards/export/` | Every ranked team for the page's filters |
| Player leaderboard | `/leaderboards/players/export/` | Every ranked player for the page's filters |
| Ranking results | `/r/<slug>/export/` | The ranking's rows for `week` and `poll` |
| Model game log | `/models/<slug>/games/export/` | Graded picks, then not-graded games, with a `status` column |
| Team game log | `/teams/<id>/games/export/` | One row per counted game of the season |

The pages show **CSV** and **JSON** links that carry the current filters
(paging is dropped, since an export is never paged).

## Query parameters

- `format`: `csv` (default), `json` or `ndjson`. Anything else answers 400.
- Everything the page takes: `category`, `stat`, `dir`, `season`, `conference`,
  `division`, `position`, `minimum`, `show_all` for leaderboards; `week` and
  `poll` for a ranking; `week`, `outcome`, `close_only`, `disagree_only` for a
  game log; `season` for a team game log. Stale values fall back to defaults,
  as they do on the page.

## Formats

- **CSV**: one header row, UTF-8, `\r\n` line ends. A text cell that starts
  with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading
  apostrophe so Excel and Sheets read it as text, never a formula. Numbers
  stay numbers, so a negative margin is not touched. Empty cells are missing
  values.
- **JSON**: one array, written one record at a time (`[`, records separated
  by commas, `]`). Not escaped, because it is not opened in a spreadsheet.
- **NDJSON**: one JSON object per line.

Column names are stat keys (`team.off_ppa`) or plain snake case, the same in
every format. Values are raw numbers, not the page's rounded text. Times are
ISO 8601 in UTC.

Filenames are `<entity>[-<season>]-<UTC timestamp>.<ext>`, for example
`team-leaderboard-off_ppa-2025-20261208T035533Z.csv`.

## Who may export

Exports need a signed-in account, even where the page itself is public: the
CollegeFootballData terms allow private use but not publishing or bulk
sharing, so the app does not hand its warehouse to anonymous visitors.
Beyond that the page's own rules apply: a ranking staff hid is exportable only
by its owner and staff, and anyone who may open a model may export its log.
Visibility is checked before the rate limit, so a refused request costs
nothing.

## Rate limit

Each member may start `EXPORT_MAX_PER_USER` exports (default 20) per
`EXPORT_WINDOW_MINUTES` (default 10). The window starts at the first export.
Past that the answer is `429` with a `Retry-After` header. Both are runtime
settings (see `docs/runtime-settings.md`). Counters live in the cache, so they
reset if the cache is flushed.

## For developers

A new export is an `ExportTable` (entity name, season, column names and a lazy
iterable of rows) returned from a small `ExportView` subclass
(`core/views/export.py`). Read from the database with
`queryset.iterator(chunk_size=CHUNK_SIZE)` or page through a service; never
build a list of every row. Tests should prove the query count does not grow
with the row count.
