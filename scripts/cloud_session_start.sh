#!/bin/bash
set -euo pipefail

# No-op in local sessions; only run inside Claude Code cloud VMs
if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

# Start services that do not persist across cached filesystem snapshots
service postgresql start >/dev/null 2>&1 || true
service redis-server start >/dev/null 2>&1 || true

# Ensure Postgres role/database exist idempotently
su - postgres -c "psql -tAc \"ALTER USER postgres WITH PASSWORD 'postgres';\"" >/dev/null 2>&1 || true
su - postgres -c "psql -tAc \"SELECT 1 FROM pg_database WHERE datname='cfb_test'\"" | grep -q 1 \
  || su - postgres -c "createdb cfb_test"

# Fast incremental dependency sync from the fresh repo clone
uv sync --frozen --quiet
if [ -f package-lock.json ] && [ ! -d node_modules ]; then
  npm ci --silent
fi
