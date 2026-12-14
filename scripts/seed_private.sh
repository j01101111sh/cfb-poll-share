#!/usr/bin/env bash
# Seed the local dev database from the private snapshots release (docs/dev-seed.md).
#
# Usage: scripts/seed_private.sh [--reset] [--force] [OWNER/REPO@TAG]
#
# The release defaults to $DEV_SEED_RELEASE. The token defaults to
# $DEV_SEED_TOKEN, otherwise it is taken from `gh auth token`, so a machine
# where you are signed in to gh needs no secrets. The token is only passed to
# the seed command through the environment, never printed or put in argv.
# Makes zero CFBD calls. Never commits or writes snapshot data into the repo.
set -euo pipefail

cd "$(dirname "$0")/.."

usage() {
    echo "Usage: $0 [--reset] [--force] [OWNER/REPO@TAG]" >&2
    echo "  --reset  drop and recreate the dev database first (asks to confirm)" >&2
    echo "  --force  seed even if games already exist" >&2
}

reset=0
force=0
release="${DEV_SEED_RELEASE:-}"
while [ $# -gt 0 ]; do
    case "$1" in
        --reset) reset=1 ;;
        --force) force=1 ;;
        -h | --help) usage; exit 0 ;;
        -*) echo "Unknown option: $1" >&2; usage; exit 2 ;;
        *) release="$1" ;;
    esac
    shift
done

if [ -z "$release" ]; then
    echo "No release given. Pass OWNER/REPO@TAG or set DEV_SEED_RELEASE." >&2
    exit 2
fi
case "$release" in
    */*@*) ;;
    *) echo "Release must look like OWNER/REPO@TAG, got: $release" >&2; exit 2 ;;
esac

token="${DEV_SEED_TOKEN:-}"
if [ -z "$token" ]; then
    if ! command -v gh > /dev/null; then
        echo "Set DEV_SEED_TOKEN or install gh and run 'gh auth login'." >&2
        exit 1
    fi
    # A repository-scoped GITHUB_TOKEN (Codespaces) cannot see the private repo.
    token="$(env -u GITHUB_TOKEN gh auth token 2> /dev/null || true)"
    if [ -z "$token" ]; then
        echo "gh is not signed in. Run: unset GITHUB_TOKEN && gh auth login" >&2
        exit 1
    fi
fi
export DEV_SEED_TOKEN="$token"

# Games already present (the codespace seeds the synthetic sample on create).
# Layering real data over it leaves the invented teams behind, so offer a reset.
if [ "$reset" -eq 0 ] && [ "$force" -eq 0 ]; then
    has_games="$(uv run python manage.py shell -c \
        'from stats.models.game import Game; print("yes" if Game.objects.exists() else "no")' \
        2> /dev/null | tail -n 1 || true)"
    if [ "$has_games" = "yes" ]; then
        echo "The database already has games (likely the synthetic sample)." >&2
        if [ -t 0 ] || [ "${SEED_ASSUME_YES:-}" = "1" ]; then
            echo "Seeding real data over it leaves the sample's invented teams in place." >&2
            reset=1
        else
            echo "Re-run with --reset (drop and reseed) or --force (seed over it)." >&2
            exit 1
        fi
    fi
fi

if [ "$reset" -eq 1 ]; then
    if [ "${SEED_ASSUME_YES:-}" != "1" ]; then
        read -r -p "Drop and recreate the dev database? [y/N] " answer
        case "$answer" in
            y | Y | yes) ;;
            *) echo "Aborted." >&2; exit 1 ;;
        esac
    fi
    psql "${RESET_DATABASE_URL:-postgres://postgres:postgres@postgres:5432/postgres}" \
        -c 'DROP DATABASE IF EXISTS cfb WITH (FORCE)' -c 'CREATE DATABASE cfb'
    uv run python manage.py migrate --noinput
    # Recreate the first-admin setup (token or env admin) the reset removed.
    uv run python manage.py run_startup_hooks
fi

args=(--release "$release" --token-env DEV_SEED_TOKEN)
if [ "$force" -eq 1 ]; then
    args+=(--force)
fi
exec uv run python manage.py seed_dev_data "${args[@]}"
