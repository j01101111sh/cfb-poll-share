# Manual sync and the backfill wizard

Staff open `/ops/sync/` (linked from `/ops/`) to run syncs by hand. The pages
open only to active staff (anonymous visitors go to login, other users get 404), like the rest of `/ops/`, and never call
CFBD themselves: every action is handed to the worker as a task.

| Action | Where | CFBD calls |
| --- | --- | --- |
| Sync now / re-sync one week | `POST /ops/sync/manual/` | Every resource's `season_calls` plus one quota snapshot (an upper bound for a single week) |
| Backfill wizard | `POST /ops/sync/backfill/` | The E5-15 plan: per season, the picked resources' `season_calls` plus one snapshot |
| Cancel | `POST /ops/sync/cancel/` | None |

## Two steps, no JavaScript

Each form posts once to show the priced estimate (the quota used, the calls
usable before the `QUOTA_PAUSE_PERCENT` reserve, the total) and again with
`confirm=on` to start. A plan that does not fit before the reserve, or has
nothing to do, has no confirm button, and a forged confirm is refused by the
same check. A sync cannot start while another run is in progress. It also cannot start
without a CFBD API key or a live task worker (a recent heartbeat, which the
scheduler triggers); the page shows what is missing and nothing is queued.

## Picking resources

No resource is ticked when the wizard opens, so a run never starts with a pick
you did not make. **Check all** and **Check none** (shown when JavaScript is on)
set every box at once. Ticking every resource is a normal backfill (`kind=backfill`, whole seasons).
Ticking only some runs those resources as `incremental` runs and prices only
them. A partial run never marks a season loaded, so a later full backfill still
fills the gaps. Dependencies are not added for you.

## Data coverage grid

"Data in the database" shows seasons across and data types down. A green check
means a whole-season run (full, incremental, backfill or re-derive) finished
that resource, even if the run failed later. A distinct "..." marks the
resource a running sync is fetching now. A red X means not started. Game status
runs and one-week re-syncs do not count. The grid reads only `SyncRun` rows and
makes no CFBD calls. Each cell has a text label for screen readers.

## Progress and cancel

The "Running now" panel (`/ops/sync/running/`, polled every 5 s with htmx)
shows each running `SyncRun` as resources finished over resources to run, and
its calls so far. Cancel sets `SyncRun.cancel_requested`. The orchestrator
checks it before each resource, so the run finishes the resource it is on,
then fails with the error `Cancelled by staff` and names no failed resource.
A cancelled backfill does not start its later seasons. Running it again resumes
after the resources that finished, with no repeat calls.

## Queued jobs

A `SyncRun` row only exists once a worker starts the task, so a job that was
enqueued but not yet picked up would be invisible. The same panel lists these
under "Waiting for a worker", in start order, with what each covers and how
long it has waited. They are read from the `django_tasks_db` table
(`stats/services/queued_jobs.py`, sync tasks only: manual sync, backfill,
restart). If no worker has reported in recently, the list warns that the jobs
may not start. The confirmation page notes how many jobs are already waiting,
so a second click does not queue a duplicate by accident. Reading the queue
makes no CFBD calls. Removing a queued job is not supported yet.

## API calls and responses of a run

Every run has a page at `/ops/sync/runs/<id>/` (staff only, login redirect or 404 for everyone
else). It shows the run's status, error and finished resources, and a table of
every CFBD call the run sent: endpoint, params, HTTP status, outcome, try
number, time taken and error text. Open a call for its request details and the
archived response, decoded and pretty-printed (cut at 50,000 characters).

Reach it from the "Sync runs" table on `/ops/`, the "Running now" panel, or the
link in a "Data sync failed" notification. Only successful calls keep a
response. For an HTTP error the call log keeps the start of CFBD's error message
(for example why a request was a 400), up to 200 characters.

The same records are in the admin site (`ApiCallLog`, `RawResponse`, `RawBody`,
`SyncRun`), with indented params and decoded bodies. The primary nav shows an
"Operations" link to staff.

## Restarting a failed sync

Open a failed run from the recent runs list and press "Restart this sync". The
confirmation prices only what is left (resources the run did not finish; weeks
or games already stored are skipped, so the figure is an upper bound). The
run page also lists the weeks or games that failed and why. See
`sync-framework.md` for how units are tracked. Status and re-derive runs have no
button: status checks repeat on their schedule and a re-derive makes no calls.
