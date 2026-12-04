# Conferences, teams and season memberships (E5-04)

`stats.services.sync_teams.sync_teams` is registered as the `teams` resource.
It follows ADR 0005: diff, then upsert only what changed
(`stats.services.diff_upsert`).

## Models

| Model | Key | Holds |
| --- | --- | --- |
| `Season` | `year` (primary key) | Nothing else. |
| `Conference` | `cfbd_id` | Name, short name, abbreviation, classification. |
| `Team` | `cfbd_id` | Identity only: school, mascot, colours, alternate names, logo path. |
| `TeamSeason` | `(team, season)` | `conference` (null if unknown) and `classification` (`fbs` or `fcs`). |

Realignment is a different `TeamSeason` value in a later season. Syncing a
season only writes that season's `TeamSeason` rows, and `Team` identity is only
refreshed when no later season exists for the team, so backfilling 2020 never
overwrites a 2026 mascot. Teams that CFBD does not classify as FBS or FCS are
skipped here; lower-division opponents arrive from `/games` (E5-05).

## CFBD calls

Two per run: `/conferences` and `/teams?year=<season>`. A run narrowed to one
week skips the sync (zero calls) when that season's memberships are already
stored. A full or backfill run costs 2 calls per season; a backfill of ten
seasons costs 20. Logo downloads are not CFBD calls.

The response shapes come from the `cfbd-python` models, not the live API, and
the fixtures in `core/tests/fixtures/cfbd/` are hand-written. If `/teams` does
not return `classification`, no teams are kept and an error is logged.

## Logos

Each team's first logo URL is downloaded once, only when `Team.logo_path` is
blank, into `MEDIA_ROOT` (`DATA_DIR/media/team-logos/<cfbd_id>.<ext>`, so it
lives on the data volume and should be backed up with it). Only https, PNG,
JPEG, WebP or GIF, up to 512 KiB, with no redirects. SVG is refused. A failed
download is logged and retried by the next sync.

Logos are served at `/team-logos/<cfbd_id>/` by `stats.views.team_logo`, so the
CSP's `img-src 'self'` stays as it is. The view is public and cached for a day.
