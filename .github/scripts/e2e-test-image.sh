#!/usr/bin/env bash
# Run the browser tests (e2e/, docs/e2e.md) against a built image.
#
# Usage: e2e-test-image.sh <image ref> [pytest args...]
#
# E2E_SHARD=<i>/<n> (for example 2/3) runs only the i-th of n contiguous slices
# of the sorted e2e/test_*.py modules, so CI can split a viewport across jobs.
# Modules build their own state through fixtures, so any slice can run alone;
# the slices are contiguous so a module that must run last stays in the last one.
#
# Starts compose.yaml (web, worker, scheduler, PostgreSQL, Redis) with the image
# swapped in, waits for /readyz, then runs pytest-playwright from the host
# against http://localhost:8000. Management commands the tests need (seeding the
# sample season, the replay harness, reading the setup token) run through
# `docker compose exec` in the web container. Logs of every service and the
# test output (screenshots of failures) are written under $E2E_LOG_DIR
# (default e2e-logs/), which the workflow uploads when the job fails.
set -euo pipefail

image=$1
log_dir=${E2E_LOG_DIR:-e2e-logs}
compose=(docker compose --file compose.yaml --file .github/e2e/compose.override.yaml)
export E2E_IMAGE=$image

cleanup() {
  mkdir -p "$log_dir"
  "${compose[@]}" ps --all > "$log_dir/ps.txt" 2>&1 || true
  for service in $("${compose[@]}" config --services); do
    "${compose[@]}" logs --no-color --timestamps "$service" \
      > "$log_dir/$service.log" 2>&1 || true
  done
  "${compose[@]}" down --volumes --timeout 10 > /dev/null 2>&1 || true
}
trap cleanup EXIT

"${compose[@]}" up --detach

# /readyz needs the database, Redis, applied migrations and a worker heartbeat.
ready=false
for _ in $(seq 1 120); do
  if curl --silent --ipv4 --fail --output /dev/null http://localhost:8000/readyz; then
    ready=true
    break
  fi
  sleep 2
done
if [ "$ready" != true ]; then
  echo "e2e: /readyz did not return 200 within 240 s" >&2
  exit 1
fi

# The tests reach the stack's own tools through this prefix (see
# e2e/support/config.py). -T: there is no terminal in CI.
export E2E_EXEC="${compose[*]} exec -T web"
export E2E_BASE_URL=http://localhost:8000
export E2E_DATA_DIR=/data

# The replay harness needs time-machine, which is a dev dependency and so not in
# the image. Install the locked version beside the app, outside its virtualenv,
# for this throwaway container only.
time_machine=$(awk '/^name = "time-machine"/ {getline; gsub(/[^0-9.]/, "", $3); print $3; exit}' uv.lock)
"${compose[@]}" exec -T --user root web \
  /usr/local/bin/python -m pip install --quiet --no-cache-dir \
  --target /tmp/dev-deps "time-machine==$time_machine"
export E2E_EXTRA_PYTHONPATH=/tmp/dev-deps

targets=(e2e)
if [[ -n ${E2E_SHARD:-} ]]; then
  shard=${E2E_SHARD%/*}
  shards=${E2E_SHARD#*/}
  modules=(e2e/test_*.py)
  total=${#modules[@]}
  start=$(( (shard - 1) * total / shards ))
  end=$(( shard * total / shards ))
  targets=("${modules[@]:start:end-start}")
  echo "e2e shard $shard of $shards: ${targets[*]}"
fi

mkdir -p "$log_dir"
uv run pytest -c e2e/pytest.ini "${targets[@]}" --output "$log_dir/results" "${@:2}"
