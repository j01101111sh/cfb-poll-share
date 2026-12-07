# Stat definitions

Every stat the app shows, ranks or models has one `StatDefinition` row (ADR
0005). It holds the label, unit, polarity, decimals, minimum sample and source,
so leaderboards, the ranking builder and the sync code read stats the same way.

## The definitions file

`stats/data/stat_definitions.json` is the source of truth. It is versioned in
git, is formatted by the `pretty-format-json` hook, and is validated when it loads: unknown or missing
fields, wrong types, bad choices, duplicate keys, and two stats reading the same
source field are all errors.

- **Key.** `team.<name>` or `player.<name>` in snake_case. Keys are stable and
  never reused for a different stat.
- **Polarity.** `higher_is_better` is false for stats such as turnovers lost,
  sacks allowed and defensive PPA allowed.
- **Unit.** `fraction` values run 0 to 1 and are shown as a percentage (and
  `decimals` counts the places of that percentage). `percent` values run 0 to
  100. `ppa` is predicted points added per play.
- **Rates.** `is_rate` stats need a minimum sample: `sample_basis` says what it
  is counted in and `default_qualifier_minimum` is the default (`stats/services/qualifiers.py` applies it, see `docs/leaderboards.md`).
- **Family.** Stats that measure nearly the same thing share a `family`, so the
  ranking builder can warn about overlap (E7-03).
- **Source.** `source_endpoint` and `source_field` name where a synced value
  comes from: `stats/season` uses the `statName`, `stats/season/advanced` uses a
  dotted path such as `defense.ppa`, and `stats/player/season` uses
  `<category>/<statType>`. A sync that meets a field with no definition must log
  it. Derived stats (`is_derived`) have no source; E5-07 computes them.
- **Deprecated.** Set `deprecated` instead of removing an entry.

The CFBD field names were taken from the API documentation and the generated
client, not from live responses (the host is blocked here). E5-07 and E5-09
must confirm each against a recorded fixture and correct the file if needed.

## Net stats

A net stat is the better side of an offense/defense pair minus the other side,
for example `team.net_success_rate` = success rate − success rate allowed. Each
is derived (computed in SQL from the two stored inputs, never stored), always
higher-is-better, and null when either input is missing. They are defined by
`NET_PAIRS` in `stats/services/derived_team_stats.py`, which the audit test
checks against the definitions file.

For stuff rate and havoc the defense side is the better-when-higher one, so
those read "created minus suffered" (defensive havoc rate − havoc rate the
offense allows). Net yards per play is yards per play − yards per play allowed.

Not given a net version, on purpose: total PPA, play and drive counts (volumes,
not efficiencies); per-game yards and points (volume; scoring margin already
exists); third-down rate (no defensive counterpart is synced). The label is the
only description, so each says what it nets ("Net success rate"). They sit on
the leaderboard column picker beside their source stats (Efficiency and Defense
tabs).

## Seeding

`seed_stat_definitions` upserts by `key`, writes only rows that differ, and
never deletes. It runs at every container start as a startup hook, before the
admin bootstrap, and by hand with:

    uv run python manage.py seed_stat_definitions

The file wins: editing a seeded row in the database is undone at the next start.
A key removed from the file stays in the database, because stat facts and
rankings point at it.
