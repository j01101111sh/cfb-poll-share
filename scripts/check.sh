#!/usr/bin/env bash
set -u

run_frontend=false
run_full=false
for arg in "$@"; do
  case "$arg" in
    --frontend) run_frontend=true ;;
    --full) run_full=true ;;
  esac
done

tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT

failed=0

run_step() {
  local label="$1"
  shift
  local log="$tmpdir/step.log"

  if "$@" >"$log" 2>&1; then
    printf '[PASS] %s\n' "$label"
  else
    printf '[FAIL] %s\n' "$label"
    cat "$log"
    printf '\n'
    failed=1
  fi
}

run_step "ruff check" uv run ruff check .
run_step "ruff format" uv run ruff format --check .
run_step "ty check" uv run ty check
run_step "pre-commit" uv run pre-commit run --all-files
run_step "django check" uv run python manage.py check
run_step "migrations check" uv run python manage.py makemigrations --check --dry-run
run_step "config reference" uv run python manage.py generate_config_reference --check
run_step "stat range table" uv run python manage.py generate_stat_range_reference --check
if [[ "$run_full" == true ]]; then
  # Everything, with the coverage gates; this is what CI runs.
  run_step "pytest (full, coverage gates)" uv run pytest -q --tb=short
else
  # Skips the slow seed tests, which also means no coverage gate; CI enforces it.
  run_step "pytest (not slow, no coverage gate)" uv run pytest -q --tb=short --no-cov -m "not slow"
fi

if [[ "$run_frontend" == true ]]; then
  run_step "npm typecheck" npm run typecheck
  run_step "npm build" npm run build
fi

exit "$failed"
