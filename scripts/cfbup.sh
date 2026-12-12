#!/usr/bin/env bash
# Start web, worker, scheduler and the Vite watcher (Procfile.dev) under honcho.
# Holds a lock so a second copy stops with a clear message instead of a second
# Vite watcher failing on Vite's own build lock.
#
# `--auto` is used by the VS Code folderOpen task. VS Code can fire that task
# more than once per codespace start (for example again after the window
# reloads into the dev container), so when --auto finds a running copy it exits
# quietly with status 0 instead of warning.
set -euo pipefail

cd "$(dirname "$0")/.."
LOCK="${TMPDIR:-/tmp}/cfbup.lock"

exec 9>"$LOCK"
if ! flock -n 9; then
    if [[ "${1:-}" == "--auto" ]]; then
        exit 0
    fi
    echo "cfbup is already running (it starts by itself in a terminal tab when the codespace opens)." >&2
    echo "Switch to that terminal, or stop it with Ctrl-C there before starting another." >&2
    exit 1
fi

exec uv run honcho -f Procfile.dev start
