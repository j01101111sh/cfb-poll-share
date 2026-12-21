# CSV and JSON exports

Four pages offer a download of the data they show. Each export is a streaming
response: rows are encoded and sent as they are read, so a 10,000-row export
uses the same memory as a 10-row one.

| Export | URL | Rows |
| ------ | --- | ---- |
| Team leaderboard | `/leaderboards/export/` | Every ranked team for the page's filters |
| Player leaderboard | `/leaderboards/players/export/` | Every ranked player for the page's filters |
| Ranking results | `/r/<slug>/export/` | The ranking's rows for `week` and `poll` |
| Model game log | `/models/<slug>/games/export/` | Graded picks, then not-graded games, with a `status` column |
| Ranking Reddit post | `/r/<slug>/reddit/` | The ranking's rows as a Markdown table (E11-08) |
| Team game log | `/teams/<id>/games/export/` | One row per counted game of the season |

The pages show **CSV** and **JSON** links that carry the current filters
(paging is dropped, since an export is never paged).

## Query parameters

- `format`: `csv` (default), `json` or `ndjson`. Anything else answers 400.
- Everything the page takes: `category`, `stat`, `dir`, `season`, `conference`,
  `division`, `position`, `q` (team search, team board only), `minimum`,
  `show_all` for leaderboards; `week` and
  `poll` for a ranking; `week`, `outcome`, `close_only`, `disagree_only` for a
  game log; `season` for a team game log. Stale values fall back to defaults,
  as they do on the page.

## Formats

Every export offers CSV, JSON and NDJSON. A ranking export (`/r/<slug>/export/`)
also offers **Excel**, `?format=xlsx` (see below).

- **CSV**: one header row, UTF-8, `\r\n` line ends. A text cell that starts
  with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading
  apostrophe so Excel and Sheets read it as text, never a formula. Numbers
  stay numbers, so a negative margin is not touched. Empty cells are missing
  values.
- **JSON**: one array, written one record at a time (`[`, records separated
  by commas, `]`). Not escaped, because it is not opened in a spreadsheet.
- **NDJSON**: one JSON object per line.

- **Excel (`.xlsx`)**: one sheet with the same columns as the CSV, a bold
  frozen header row and column widths that fit the data. Numbers are numeric
  cells, missing values are blank, and text is always stored as a string, so
  a team named `=1+1` is shown as text and never runs as a formula. A workbook
  is a zip archive and cannot be streamed, so it is built in memory (XlsxWriter,
  write-only). Only the ranking export offers it: a ranking has one row per
  team (at most a few hundred). Leaderboard and game-log exports stay streamed.

Column names are stat keys (`team.off_ppa`) or plain snake case, the same in
every format. Values are raw numbers, not the page's rounded text. Times are
ISO 8601 in UTC.

Filenames are `<entity>[-<season>]-<UTC timestamp>.<ext>`, for example
`team-leaderboard-off_ppa-2025-20261208T035533Z.csv`.

## Reddit post

`/r/<slug>/reddit/` shows the ranking as a Markdown table in a read-only text
area with a copy button; `?download=1` saves it as `.md`. `?week=` and `?poll=`
work as on the ranking page. The table has rank, team, record (counted games,
as of the week's cutoff for a past week), score (omitted for a hand-ordered
ranking) and a `vs <poll>` column for each poll released that week. Titles and
team names are escaped so a `|`, `[`, `*` or `_` cannot break the table. The
footer links back to the ranking only when it is shared with everyone on the
instance: a link-only or staff-hidden ranking never has its permalink written
into the post. Only the download counts toward the rate limit.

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
