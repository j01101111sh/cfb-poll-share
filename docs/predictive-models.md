# Predictive models

A predictive model is a frozen copy of a ranking recipe that makes picks
(E8). This page covers the model and the "Make predictive" step (E8-02).

## Making a model

`predictions.services.classify.make_predictive(user, ranking)` creates
version 1. On a ranking's page, **Make predictive** posts to
`/rankings/<slug>/make-predictive/`, which calls it.

- The ranking's options and weighted stats are copied by value into
  `PredictiveModel.config_snapshot`, with a SHA-256 `config_hash` of the
  canonical JSON. Editing or deleting the ranking later never changes the model.
- The model belongs to the member who classified it and starts `link_only`.
  Only the ranking's owner may classify it (the same rule as editing it); to
  predict from someone else's ranking, fork it first. The button is shown to
  the owner only.
- The slug is `<base_slug>-v<version>`. `base_slug` comes from the name; if
  another model already uses it, a short random suffix is added.
- `hfa_points` defaults to 2.5 and must be between -10 and 15.
- `k` and `sigma` stay empty until the first pick run fits or defaults them
  ([ADR 0006](adr/0006-composite-to-margin-and-win-probability.md), [picks](picks.md)).
- `retired_at` is for retiring (E8-05).

## Locking and versions (E8-03)

`generate_picks` fits `k`/`sigma`, then calls `services.lock.lock_model(model)`
before the model's first pick, which sets `first_locked_at` once. From then on
the recipe (`config_snapshot`, `config_hash`), `hfa_points`, `k`, `sigma` and
`params_fitted` are frozen:

- `PredictiveModel.save()` raises `ModelLockedError` (a `ValidationError`) if
  any of them differ from the stored row.
- A PostgreSQL trigger (`predictions_locked_model_guard`, migration 0003)
  rejects the same changes, so a bulk `QuerySet.update()` cannot bypass the rule.
- Name, description and visibility stay editable. The admin makes the frozen
  fields read-only on a locked model.
- `services.edit.update_model` edits a model (owner only); `services.fork.fork_model`
  creates the next version (`<base>-v<n+1>`) with `parent` set. The fork starts
  unlocked and tracks games from its own creation; the old version keeps
  tracking. A new recipe clears `k` and `sigma` so they refit.

Changing the frozen field list means changing `LOCKED_FIELDS` and a new
migration for the trigger.

## What a model tracks

A model only predicts games that kick off after it was created
(`predictions.services.tracking.tracks_game`). Nothing is back-filled into
forward results, and a retired model tracks nothing new.

## Backtests

How a recipe would have done in past seasons, kept apart from forward
results: [backtests.md](backtests.md).

## Not built yet

The full classification form with HFA input (E8-07), the "Fork as v{n+1}"
button and edit page (E8-07/E8-08), pick generation (E8-04) and the picks pages
(E8-08).
