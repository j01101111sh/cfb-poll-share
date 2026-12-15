# Seeding the dev database without CFBD calls

`manage.py seed_dev_data` (alias `cfbseed` in the dev container) fills a
development database from recorded CollegeFootballData (CFBD) responses. It
replays them through the normal syncs, so the rows are the ones a real sync
would write, and it makes **zero CFBD calls**: no quota, no API key needed.

Use it so a new or reset codespace has data to look at straight away. It never
runs in production: it refuses unless the settings module is
`config.settings.dev` or `config.settings.test`.

## 1. The default seed

```sh
cfbseed
```

This loads the small sample recorded by `record_cfbd_fixtures`, which lives in
`core/tests/fixtures/cfbd/` (a trimmed slice of one season: a handful of teams,
games, stats, polls and lines). The sample is **synthetic**: team, player and
venue names are invented and the numbers are not real, so you will not see
real teams on the pages. For real data use a snapshot (section 3). It prints a line such as
`Seed run 1 succeeded: 1234 rows, 15 recorded requests, 0 CFBD calls.`

A new codespace runs it once on create when the database is empty. Check the
result on `/leaderboards/` or in the admin. The run is listed on `/ops/` as a
"Re-derive from the archive" run.

The sample is deliberately small, so some polls and rosters point at teams
that were trimmed away and are skipped. Section 3 gives you full data.

## 2. Seeding again: `--force` and `--if-empty`

`cfbseed` stops with "The database already has games" when games exist, so it
cannot pile data onto a database you care about.

- `cfbseed --force` seeds anyway. Seeding is an upsert, so repeating it
  changes nothing that is already there.
- `cfbseed --if-empty` does nothing, successfully, when games exist. The dev
  container uses it.
- For a clean start, run `cfbresetdb` and then `cfbseed` (see
  [`codespaces.md`](codespaces.md), section 7).

## 3. Full data: one snapshot per season

A **snapshot** is a folder, `.zip` or `.tar.gz` holding
`recorded_manifest.json` (each file name mapped to the `endpoint` and `params`
that produced it) and one JSON body per request. You build them from a real
sync, once, then reuse them in every codespace. Keep **one snapshot per
season**: past seasons never change, so only the current season is ever
re-exported.

1. In a database that has real syncs, for example your first codespace after
   adding your CFBD key, load the seasons you want. Use
   `cfbd_backfill --seasons 2021-2025` for the past ones (see
   [`backfill.md`](backfill.md), which estimates the calls first) and a normal
   sync for the current season. Every response is archived as it arrives.
2. Export one archive per season (no CFBD calls):

   ```sh
   uv run python manage.py export_cfbd_snapshot \
     --season 2021 --season 2022 --season 2023 --season 2024 --season 2025 \
     --season 2026 --output snapshots/
   ```

   This writes `snapshots/cfbd-2021.tar.gz` through `cfbd-2026.tar.gz`, the
   names `--release` looks for. Each keeps the newest archived response per
   request for that season, plus season-less requests such as `/conferences`.
   With a single `--season`, `--output` may also be one `.tar.gz` file.
3. Seed any empty database from them. Several `--from` sources replay oldest
   season first, so the newest season's team names and logos win:

   ```sh
   cfbseed --from snapshots/cfbd-2024.tar.gz --from snapshots/cfbd-2025.tar.gz
   ```

Team logos are images, not CFBD responses, and a team's logo is the same in
every season, so they ship as **one separate asset** next to the seasons:

```sh
uv run python manage.py export_cfbd_logos --output snapshots/cfbd-logos.tar.gz
```

It holds a `logos/` folder with one file per team and `logos_manifest.json`
mapping each CFBD team id to its file. Only logos already downloaded by a teams
sync are exported. Upload it to the same release as the seasons. `--release`
(and plain `cfbseed` with `DEV_SEED_RELEASE`) restores it automatically after
seeding when the release has a `cfbd-logos.tar.gz`; otherwise pass
`--logos snapshots/cfbd-logos.tar.gz` (a folder, `.zip`, `.tar.gz` or https URL).
Logos are copied into `MEDIA_ROOT` and set on each team with no download. A
release without the asset seeds as before, and a logos archive that cannot be
read only prints a warning; the data stays seeded.

A request a snapshot does not hold is skipped and counted, so a partial
snapshot still seeds what it has. `--season N` is only for a single `--from`
whose manifest names no season.

## 4. Hosting the snapshots privately

CFBD's [terms](https://collegefootballdata.com/terms) allow you to cache their
data privately but prohibit publishing it as a standalone dataset or bulk
download. So host the snapshots **only** in a private repository that only you
can read. Never make that repository public, never share the token, and do not
give other people access: each developer builds their own snapshots from their
own CFBD key.

The example uses one release in a private GitHub repository. Nothing in the
app is tied to GitHub for `--from`: any https URL that accepts a bearer token
works. `--release` uses the GitHub API.

1. **Sign `gh` in as yourself.** In a codespace, `gh` uses the codespace's
   `GITHUB_TOKEN`, which can only see `cfb-poll-share`, so every `gh` call
   against the snapshots repository fails with `HTTP 404`. Do this once,
   before any step below:

   ```sh
   unset GITHUB_TOKEN && gh auth login
   ```

   `unset` only lasts for that terminal, so repeat it in a new one.
2. **Create a private repository** for the snapshots, for example
   `<you>/cfb-snapshots`. `--add-readme` gives it a first commit; GitHub
   refuses to create a release in an empty repository.

   ```sh
   gh repo create <you>/cfb-snapshots --private --add-readme
   ```
3. **Upload every season as an asset of one release:**

   ```sh
   gh release create snapshot --repo <you>/cfb-snapshots \
     --title "CFBD snapshots" --notes "Exported with export_cfbd_snapshot" \
     snapshots/cfbd-*.tar.gz
   ```
4. **Create a token that can read only that repository.** GitHub Settings,
   Developer settings, Fine-grained personal access tokens: select the
   snapshots repository only, with **Contents: Read-only**, and a sensible
   expiry.
5. **Store the release and the token as Codespaces secrets.** GitHub Settings,
   Codespaces, Secrets, New secret, each with `cfb-poll-share` selected under
   repository access:
   - `DEV_SEED_RELEASE` = `<you>/cfb-snapshots@snapshot`
   - `DEV_SEED_TOKEN` = the token

   Secrets arrive as environment variables in **new** codespaces; in an
   existing one, rebuild it or open a fresh terminal after adding them.
6. **Seed from the release.** Every asset named `cfbd-<year>.tar.gz` is
   fetched and replayed, oldest season first; other assets are ignored:

   ```sh
   cfbresetdb   # only if the database already has data; also re-runs first-admin setup
   cfbseed --release <you>/cfb-snapshots@snapshot --token-env MY_TOKEN
   ```

   With `DEV_SEED_RELEASE` and `DEV_SEED_TOKEN` set, plain `cfbseed` does the
   same. `--token-env` takes the **name** of a variable, never the token, so it
   stays out of shell history. The token is sent only over https to the
   GitHub API, masked in logs, and dropped if a redirect leaves the original
   host (GitHub redirects downloads to its storage host).

### One command: `scripts/seed_private.sh`

On any machine where `gh` is signed in as you, you do not need the secrets:

```sh
scripts/seed_private.sh <you>/cfb-snapshots@snapshot          # seed an empty database
scripts/seed_private.sh --reset <you>/cfb-snapshots@snapshot  # drop, migrate, then seed
scripts/seed_private.sh --force                               # seed over existing games
```

A new codespace already holds the synthetic sample, so the script notices
existing games. At a terminal it offers to reset the database first (seeding
over the sample would leave its invented teams behind); without a terminal it
stops and asks for `--reset` or `--force`.

`DEV_SEED_RELEASE` and `DEV_SEED_TOKEN` are not something you look up: you
create both in section 4 (a private snapshots repository with a release, and a
fine-grained token that can read only that repository). If you have not done
section 4 yet, start there; `gh auth login` replaces the token on your own
machine.

A release seeds only the seasons `CFBD_BACKFILL_SEASONS` selects (the same ones the
first sync loads, newest first); pass `--all-seasons` to load every asset.

The release can come from `DEV_SEED_RELEASE` instead of the argument. The token
is `DEV_SEED_TOKEN` when set, otherwise `gh auth token` (with `GITHUB_TOKEN`
ignored, since the Codespaces one cannot see the private repository). It
reaches `cfbseed` only through the environment and is never printed. `--reset`
asks before dropping the database; it uses the same connection as
`cfbresetdb` (override with `RESET_DATABASE_URL`). Snapshot data is never
written into the repository.

### Automatic seeding on create

A new codespace runs `seed_dev_data --if-empty` after migrating. With the two
secrets set it seeds from the release; otherwise it seeds the committed
sample. If the release cannot be fetched (expired token, no network) it logs a
warning and falls back to the sample, so creating a codespace never fails
because of seeding. A release named on the command line with `--release` does
not fall back: it is an error.

### Refreshing

Past seasons do not change, so in-season you only replace the current one,
from a database that has synced it:

```sh
uv run python manage.py export_cfbd_snapshot --season 2026 --output snapshots/cfbd-2026.tar.gz
gh release upload snapshot snapshots/cfbd-2026.tar.gz --clobber --repo <you>/cfb-snapshots
```

When a new season starts, export it and `gh release upload` it without
`--clobber`; the older assets stay as they are. Codespaces created afterwards
pick it up. An existing database is not changed: `cfbresetdb` and `cfbseed`
reload it.

If you see `HTTP 404`, the token cannot read the repository or the release tag
is wrong. `HTTP 401` means the token is wrong or expired. `The release has no
cfbd-<season>.tar.gz assets` means the asset names do not match. Plain
`http://` URLs are refused, and a single download over 512 MB is cut off.

### Full update checklist

Run this on a machine with your CFBD key, a database holding real data and
`gh` signed in as you (`unset GITHUB_TOKEN && gh auth login` in a codespace).
Replace `<you>` and the seasons as needed.

1. **Check the quota** on `/ops/`. A normal sync is cheap; the optional
   efficiency load in step 3 is about 700 calls per season.
2. **Sync live.** Current season: run the sync from `/ops/sync/` (a full run
   includes the `ratings` resource, which stores SP+, FPI, SRS and Elo;
   see [`ratings-sync.md`](ratings-sync.md)). Past seasons that are not loaded
   yet: `uv run python manage.py cfbd_backfill --seasons 2021-2025 --dry-run`,
   then rerun with `--yes` ([`backfill.md`](backfill.md)). Ratings keep only
   the latest value, so re-sync them close to when you export.
3. **Optional, game efficiency.** One season per month, with
   `FEATURE_GAME_EFFICIENCY=true` and the `game_advanced` resource chosen in
   the backfill wizard. Follow [`game-efficiency.md`](game-efficiency.md).
4. **Export each season you changed** (no CFBD calls):

   ```sh
   uv run python manage.py export_cfbd_snapshot --season 2025 --season 2026 --output snapshots/
   ```

5. **Export logos** (only logos a teams sync already downloaded):

   ```sh
   uv run python manage.py export_cfbd_logos --output snapshots/cfbd-logos.tar.gz
   ```

6. **Upload.** `--clobber` replaces an asset of the same name:

   ```sh
   gh release upload snapshot snapshots/cfbd-2025.tar.gz snapshots/cfbd-2026.tar.gz \
     snapshots/cfbd-logos.tar.gz --clobber --repo <you>/cfb-snapshots
   ```

7. **Verify with a fresh seed** in a scratch or reset database (it drops data):

   ```sh
   FEATURE_GAME_EFFICIENCY=true scripts/seed_private.sh --reset <you>/cfb-snapshots@snapshot
   ```

   Leave out `FEATURE_GAME_EFFICIENCY=true` if you skipped step 3. Read the summary:
   `0 CFBD calls`, a low or zero `N requests were not in the snapshot
   (skipped)` count, and no logo download warnings. Then open `/leaderboards/`
   and a team page: real names and logos, and ratings on a ranking's results
   page.

Never commit anything under `snapshots/`; it is real CFBD data.

### Troubleshooting the hosting steps

- **`HTTP 404` from `gh` on the snapshots repository** (`Not Found`, or the
  repository seems to be missing). `gh` is using the codespace's
  repository-scoped `GITHUB_TOKEN`. Run `unset GITHUB_TOKEN && gh auth login`
  and retry.
- **`HTTP 422: Validation Failed ... Repository is empty`** from
  `gh release create`. The repository has no commits. Add one, for example
  with `gh repo clone <you>/cfb-snapshots`, a committed `README.md` and a
  push, or recreate it with `--add-readme`.
  The failed attempt can leave a **draft release** behind. Delete it before
  retrying, or `gh release create` reports that the tag exists:

  ```sh
  gh release list --repo <you>/cfb-snapshots
  gh release delete snapshot --repo <you>/cfb-snapshots --yes
  ```

  If `gh release list` does not show it, delete the draft on the repository's
  Releases page on github.com.

## 5. Seeding from the CFBD web exporter CSVs

The CollegeFootballData [exporter](https://collegefootballdata.com/exporter)
lets you pick an endpoint, set filters and download the rows as CSV. A seed from
those CSVs needs no API key and the importer makes **zero CFBD calls**. The
columns are the API's JSON flattened, so `--from-csv` rebuilds the JSON, writes a
temporary snapshot and replays it through the same parsers as every other seed.

```sh
cfbseed --from-csv ~/Downloads/cfbd-2025          # a folder of CSVs
cfbseed --from-csv exports.zip --season 2025      # a zip, repeatable
```

1. On the exporter, open each dataset below, set **Year** to the season (and the
   filters in the table), run the query and press **Export**. Put the files in
   one folder. File names do not matter: a dataset is recognised by its header
   row.
2. Run `cfbseed --from-csv <folder>`. It prints what it read, what it skipped
   and why, then the usual seed summary.

| Exporter dataset | Filters to set | Fills |
| --- | --- | --- |
| Conferences | none | conferences |
| Teams | Year | teams, team seasons |
| Games | Year (all season types) | games |
| Games > Teams | Year, one Week at a time | team box scores |
| Games > Players | Year, one Week at a time | player box scores |
| Stats > Season | Year | team season stats |
| Stats > Season > Advanced | Year | advanced team stats |
| Stats > Player > Season | Year, one Category at a time | player season stats |
| Roster | Year | players, rosters |
| Rankings | Year | polls |
| Betting | Year | betting lines |
| Ratings > SP+, SRS, Elo, FPI | Year | computer ratings |

Rules and limits (details and the gap table are in
[`cfbd-exporter.md`](cfbd-exporter.md)):

- The same guards as every seed: dev or test settings only, and a database that
  already has games needs `--force` (a forced rerun changes nothing).
- A file that is not a known dataset, or lacks columns, is reported by name and
  **nothing** is imported.
- Teams and rosters have no season column. If the other CSVs name exactly one
  season it is used; otherwise pass `--season`.
- Exporter box scores have no team ids, and player box scores have no athlete
  ids. Team ids come from the Games CSV. Athlete ids come from the Roster and
  Player Season CSVs by exact team and name; a name that matches no one, or two
  people, is skipped and counted. Download Roster and Games > Games for the
  season along with the box scores.
- Games with no FBS or FCS team are not stored, exactly as in a real sync.

### The terms

The CFBD [terms](https://collegefootballdata.com/terms) allow private caching
and storage of API data but prohibit publishing it as a standalone dataset, a
bulk download or a mirror. The exporter is a front end on the same API (each
page is one endpoint with the same parameters and the same fields), so treat
its CSVs as API data: **keep them on your own machine or in a private store you
alone use, and never commit, attach or share them.** The repository holds only a
few-row synthetic fixture (`stats/tests/fixtures/exporter/`). Nothing here links
to a shared copy; each developer downloads their own. This is our reading of the
terms, not CFBD's answer. We have not asked CFBD whether exporter output counts
as API data, so ask them before ever hosting a bundle.

## Reference

| Command | What it does |
| --- | --- |
| `cfbseed` | Seed from the committed sample |
| `cfbseed --force` | Seed a database that already has games |
| `cfbseed --if-empty` | Seed only when there are no games |
| `cfbseed --season N` | Season to load; default is the snapshot's |
| `cfbseed --from SRC` | Folder, `.zip`, `.tar.gz` or https URL; repeat for several seasons |
| `cfbseed --from URL --token-env NAME` | Bearer token read from `$NAME` |
| `cfbseed --release owner/repo@tag` | Every `cfbd-<season>.tar.gz` asset of a release, oldest first |
| `cfbseed --from-csv SRC` | Folder, `.csv` or `.zip` of CFBD web exporter downloads; repeatable |
| `cfbseed --logos SRC` | Restore team logos from a `cfbd-logos.tar.gz` (a release's is used automatically) |
| `export_cfbd_logos --output X` | Write every downloaded team logo as one `cfbd-logos.tar.gz` |
| `export_cfbd_snapshot --season N --output X` | Build a snapshot from the raw archive; repeat `--season` for a folder of per-season archives |

A logos asset restores logos with no network call. Without them, the
teams sync downloads logos from their image host. That is not a CFBD call, and a
failed download is logged and ignored.
