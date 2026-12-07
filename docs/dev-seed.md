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

## 3. A full snapshot

A **snapshot** is a folder, `.zip` or `.tar.gz` holding
`recorded_manifest.json` (each file name mapped to the `endpoint` and `params`
that produced it) and one JSON body per request. You build one from a real
sync, once, then reuse it in every codespace.

1. In a database that has a real sync, for example your first codespace after
   adding your CFBD key (see [`codespaces.md`](codespaces.md), section 5), run
   the sync for the season you want. Every response is archived as it arrives.
2. Export it:

   ```sh
   uv run python manage.py export_cfbd_snapshot --season 2025 --output snapshot.tar.gz
   ```

   This keeps the newest archived response per request, for that season plus
   season-less requests such as `/conferences`. It makes no CFBD calls.
3. Seed any empty database from it:

   ```sh
   cfbseed --from ./snapshot.tar.gz
   ```

A request the snapshot does not hold is skipped and counted, so a partial
snapshot still seeds what it has. Add `--season N` if the manifest names no
season.

Do not commit the snapshot to this repository: it is large. Do not host it
publicly without reading CollegeFootballData's terms for redistributing their
data.

## 4. Hosting it privately and seeding from the URL

This keeps the snapshot out of the repo and lets every new codespace fetch it
with a secret. The example uses a release asset in a private GitHub repository.
Nothing in the app is tied to GitHub: any https URL that accepts a bearer token
works.

1. **Create a private repository** to hold snapshots, for example
   `<you>/cfb-snapshots`.
2. **Upload the snapshot as a release asset** (from the machine that has
   `snapshot.tar.gz`):

   ```sh
   gh release create snapshot-2025 snapshot.tar.gz --repo <you>/cfb-snapshots \
     --title "2025 snapshot" --notes "Exported with export_cfbd_snapshot"
   ```

   To refresh it later, delete the asset and upload a new one:
   `gh release upload snapshot-2025 snapshot.tar.gz --clobber --repo <you>/cfb-snapshots`.
3. **Find the asset's API URL.** A private asset is downloaded through the API,
   by id:

   ```sh
   gh api repos/<you>/cfb-snapshots/releases/tags/snapshot-2025 --jq '.assets[0].url'
   ```

   It looks like
   `https://api.github.com/repos/<you>/cfb-snapshots/releases/assets/123456789`.
   Do not use the browser `github.com/.../releases/download/...` link, which
   needs a login cookie.
4. **Create a token that can read only that repository.** GitHub Settings,
   Developer settings, Fine-grained personal access tokens: select the
   snapshots repository only, with **Contents: Read-only**, and a sensible
   expiry.
5. **Store it as a Codespaces secret.** GitHub Settings, Codespaces, Secrets,
   New secret: name it `SNAPSHOT_TOKEN` and select `cfb-poll-share` under
   repository access. It arrives as an environment variable in new codespaces;
   in an existing one, rebuild or open a fresh terminal after adding it. Also
   keep the asset URL somewhere you can paste it from; it is not secret.
6. **Seed from it** in any codespace:

   ```sh
   cfbresetdb   # only if the database already has data
   cfbseed --from "https://api.github.com/repos/<you>/cfb-snapshots/releases/assets/123456789" \
     --token-env SNAPSHOT_TOKEN
   ```

   `--token-env` takes the **name** of the variable, never the token itself, so
   the token does not land in your shell history. It is sent only as a bearer
   header over https, masked in logs, and dropped if a redirect leaves the
   original host (GitHub redirects the download to its storage host).

If you see `Download failed with HTTP 404`, the token cannot read the
repository or the asset id is stale (uploading a new asset gives it a new id).
`HTTP 401` means the token is wrong or expired. Plain `http://` URLs are
refused, and downloads over 512 MB are cut off.

## Reference

| Command | What it does |
| --- | --- |
| `cfbseed` | Seed from the committed sample |
| `cfbseed --force` | Seed a database that already has games |
| `cfbseed --if-empty` | Seed only when there are no games |
| `cfbseed --season N` | Season to load; default is the snapshot's |
| `cfbseed --from SRC` | Folder, `.zip`, `.tar.gz` or https URL |
| `cfbseed --from URL --token-env NAME` | Bearer token read from `$NAME` |
| `export_cfbd_snapshot --season N --output X` | Build a snapshot from the raw archive |

Team logos are still downloaded from their image host during the teams sync.
That is not a CFBD call, and a failed download is logged and ignored.
