#!/usr/bin/env bash
# Run a Procfile.dev process unless one is already running.
#
# Usage: once.sh <pgrep-regex> <command...>
#
# The regex is matched against full command lines and must start with "^" and
# the interpreter (python, node), so this script and honcho's shell wrapper,
# whose command lines start with bash or sh, never match themselves. When a
# match exists (started by hand, or by an earlier cfbup), report it and wait
# on it so honcho still shows the process as alive; start the command otherwise.
set -euo pipefail

pattern="$1"
shift

if running=$(pgrep -f -o -- "$pattern"); then
    echo "already running (pid $running), not starting another"
    while kill -0 "$running" 2>/dev/null; do
        sleep 2
    done
    echo "the process that was already running (pid $running) has stopped" >&2
    exit 1
fi

exec "$@"
