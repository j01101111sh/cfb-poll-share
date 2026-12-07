#!/usr/bin/env bash
# Start web, worker, scheduler and the Vite watcher (Procfile.dev) under honcho.
# Holds a lock so a second copy stops with a clear message instead of a second
# Vite watcher failing on Vite's own build lock.
set -euo pipefail

cd "$(dirname "$0")/.."
LOCK="${TMPDIR:-/tmp}/cfbup.lock"

exec 9>"$LOCK"
if ! flock -n 9; then
    echo "cfbup is already running (it starts by itself in a terminal tab when the codespace opens)." >&2
    echo "Switch to that terminal, or stop it with Ctrl-C there before starting another." >&2
    exit 1
fi

exec uv run honcho -f Procfile.dev start
