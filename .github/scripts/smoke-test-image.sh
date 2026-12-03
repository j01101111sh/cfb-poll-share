#!/usr/bin/env bash
# Start a built image with the project's Compose stack and check that it serves.
#
# Usage: smoke-test-image.sh <image ref> <expected arch: amd64|arm64>
#
# Runs compose.yaml (web, worker, scheduler, PostgreSQL, Redis) with the image
# swapped in, waits for /readyz, then checks the login page, a content-hashed
# static file with far-future cache headers, and the /admin/ redirect. Logs of
# every service are written to $SMOKE_LOG_DIR (default smoke-logs/), which the
# workflow uploads when a step fails.
set -euo pipefail

image=$1
expected_arch=$2
log_dir=${SMOKE_LOG_DIR:-smoke-logs}
# compose.yaml publishes the web service on HTTP_PORT (default 8000) and sets
# APP_BASE_URL to http://localhost:8000, which is the host Django accepts.
base=http://localhost:8000
compose=(docker compose --file compose.yaml --file .github/smoke/compose.override.yaml)
export SMOKE_IMAGE=$image

# Where the login page lives. Move this to the real login URL when E4 adds it;
# until then the admin's login page is the only one the image serves.
login_path=/admin/login/

cleanup() {
  mkdir -p "$log_dir"
  "${compose[@]}" ps --all > "$log_dir/ps.txt" 2>&1 || true
  # One file per service, including ones that have already exited.
  for service in $("${compose[@]}" config --services); do
    "${compose[@]}" logs --no-color --timestamps "$service" \
      > "$log_dir/$service.log" 2>&1 || true
  done
  "${compose[@]}" down --volumes --timeout 10 > /dev/null 2>&1 || true
}
trap cleanup EXIT

fail() {
  echo "smoke test failed: $*" >&2
  exit 1
}

# Fetch a path once and print its status code. The response headers land in
# $headers and the body in $body for the assertions below.
headers=$(mktemp)
body=$(mktemp)
fetch() {
  curl --silent --ipv4 --dump-header "$headers" --output "$body" \
    --write-out '%{http_code}' "$base$1"
}

actual_arch=$(docker image inspect --format '{{.Architecture}}' "$image")
[ "$actual_arch" = "$expected_arch" ] \
  || fail "image architecture is $actual_arch, expected $expected_arch"

"${compose[@]}" up --detach

# /readyz needs the database, Redis, applied migrations and a worker heartbeat,
# so a 200 proves the services work together. Allow slow arm64 runners 4 min.
ready=false
for _ in $(seq 1 120); do
  if [ "$(fetch /readyz || true)" = 200 ]; then
    ready=true
    break
  fi
  sleep 2
done
if [ "$ready" != true ]; then
  cat "$body" >&2 || true
  fail "/readyz did not return 200 within 240 s"
fi
echo "/readyz is 200 on $expected_arch: $(cat "$body")"

# The login page renders.
[ "$(fetch "$login_path")" = 200 ] || fail "$login_path did not return 200"
grep -qi '<form' "$body" || fail "$login_path has no form"
echo "$login_path renders"

# A content-hashed static file (name.<12 hex digits>.ext) is served with
# far-future, immutable cache headers.
static_path=$(grep -Eo '/static/[A-Za-z0-9_./-]+\.[0-9a-f]{12}\.[a-z0-9]+' "$body" | head -n 1 || true)
[ -n "$static_path" ] || fail "$login_path links no content-hashed static file"
[ "$(fetch "$static_path")" = 200 ] || fail "$static_path did not return 200"
grep -Eqi '^cache-control:.*max-age=[0-9]{7,}.*immutable' "$headers" \
  || fail "$static_path has no far-future immutable Cache-Control"
echo "$static_path is cached forever"

# An anonymous visit to the admin goes to its login page.
[ "$(fetch /admin/)" = 302 ] || fail "/admin/ did not redirect"
grep -Eqi '^location: .*/admin/login/' "$headers" \
  || fail "/admin/ does not redirect to the admin login"
echo "/admin/ redirects to the login"
