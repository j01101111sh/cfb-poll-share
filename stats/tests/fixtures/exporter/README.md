# Exporter CSV fixture

A few-row, **synthetic** stand-in for downloads from the CFBD web exporter. The
teams (Alder State, Birch Tech, Cedar A&M), players, scores and ratings are
invented; nothing here is CFBD data (CFBD's terms forbid republishing it).

- `csv/` uses the exporter's column layout, as surveyed from the site's Data
  View (see `docs/cfbd-exporter.md`). It is not a real download.
- `json/` is a snapshot (`recorded_manifest.json` plus bodies) written by hand
  to be what the API would return for the same data.

`test_exporter_import.py` seeds from each and asserts the database rows match.
The CSVs also hold rows the importer must drop (a Division II game, an unknown
athlete, an unranked school, a betting line for an unknown game).
