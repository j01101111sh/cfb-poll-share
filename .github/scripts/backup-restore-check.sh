#!/usr/bin/env bash
# Prove that the documented backup and restore (docs/backup.md) works.
#
# Usage: backup-restore-check.sh
#
# Starts the Compose stack's PostgreSQL, fills it and the app-data volume with
# known data, takes backups with the `backup` profile, deletes every volume,
# then restores onto a fresh stack and compares what comes back. Only
# PostgreSQL and the backup service run, so no application image is needed.
# Everything happens in a throwaway Compose project and temporary directory.
set -euo pipefail

project=cfb-backup-check
work=$(mktemp -d)
# A host directory, so the backups outlive the stack that wrote them, like a
# backup copied to another machine does.
export BACKUP_PATH=$work/backups
export BACKUP_KEEP=2
mkdir "$BACKUP_PATH"
compose=(docker compose --project-name "$project" --file compose.yaml --profile backup)

cleanup() {
  # Root-owned files the host user cannot delete.
  in_backups 'rm -rf /backups/* /backups/.[!.]*' > /dev/null 2>&1 || true
  "${compose[@]}" down --volumes --timeout 10 > /dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

fail() {
  echo "backup check failed: $*" >&2
  exit 1
}

sql() { "${compose[@]}" exec -T postgres psql --username cfb --dbname cfb --tuples-only --no-align "$@"; }
# Run a shell command in a backup container, so it sees /data as the app does.
in_data() { "${compose[@]}" run --rm --no-deps --entrypoint sh backup -c "$1"; }
backup() { "${compose[@]}" run --rm backup "$@"; }
# Backups are made by root in the container (mode 0700, umask 077), so a host
# runner cannot look inside $BACKUP_PATH. Inspect it from a container instead.
in_backups() { "${compose[@]}" run --rm --no-deps --entrypoint sh backup -c "$1"; }

echo "== Original stack"
"${compose[@]}" up --detach --wait postgres
sql --command "CREATE TABLE standings (team text PRIMARY KEY, wins int)" \
    --command "INSERT INTO standings VALUES ('Ohio State', 12), ('Georgia', 11)"
# The generated secret file is 0600 and owned by the app user (uid 10001).
in_data 'mkdir -p /data/media/logos \
  && echo "key-from-the-first-start" > /data/secret_key \
  && chmod 600 /data/secret_key && chown 10001:10001 /data/secret_key \
  && echo "logo-bytes" > /data/media/logos/osu.png'

echo "== Back up three times; only the newest two stay (BACKUP_KEEP=2)"
for _ in 1 2 3; do
  backup once
  sleep 1.1 # backups are named by the second
done
[ "$(backup list | wc -l)" -eq 2 ] || fail "retention did not leave exactly 2 backups"
[ -z "$(in_backups 'find /backups -name "*.partial"')" ] || fail "a partial backup was left behind"
newest=$(backup list | tail -n 1)
[ "$(in_backups "stat -c %a /backups/$newest/database.dump")" = 600 ] || fail "dump is not private"

echo "== Delete the stack and every volume"
"${compose[@]}" down --volumes --timeout 10

echo "== Fresh stack with data that the restore must replace"
"${compose[@]}" up --detach --wait postgres
sql --command "CREATE TABLE leftover (id int)"
in_data 'echo stale > /data/stale_file'
backup restore

echo "== Compare"
[ "$(sql --command "SELECT team || ':' || wins FROM standings ORDER BY team")" = $'Georgia:11\nOhio State:12' ] \
  || fail "standings table differs"
[ "$(sql --command "SELECT to_regclass('leftover') IS NULL")" = t ] || fail "the database was not replaced"
[ "$(in_data 'cat /data/secret_key')" = key-from-the-first-start ] || fail "secret_key differs"
[ "$(in_data 'stat -c "%a %u" /data/secret_key')" = "600 10001" ] || fail "secret_key mode or owner differs"
[ "$(in_data 'cat /data/media/logos/osu.png')" = logo-bytes ] || fail "cached media is missing"
in_data 'test ! -e /data/stale_file' || fail "/data was not replaced"

echo "== Bad requests fail without touching anything"
if backup restore 20000101T000000Z; then fail "restoring a missing backup succeeded"; fi
if backup restore ../etc; then fail "restoring a path succeeded"; fi
[ "$(sql --command "SELECT count(*) FROM standings")" = 2 ] || fail "a failed restore changed the data"

echo "Backup and restore check passed"
