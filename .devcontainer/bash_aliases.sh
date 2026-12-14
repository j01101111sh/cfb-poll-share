#! /bin/bash

alias dj='uv run python manage.py'
alias pcr='uv run pre-commit run'
alias ll='ls -al'
alias djr='dj runserver'
alias djt='uv run pytest'
alias djc='dj collectstatic --noinput'
alias djmm='dj makemigrations'
alias djm='dj migrate'
# Fill an empty dev database from recorded CFBD responses (zero API calls).
alias cfbseed='dj seed_dev_data'
alias prunelocal="git fetch --prune && git branch -vv | grep ': gone]' | awk '{print \$1}' | xargs git branch -D"
alias gac='git add . && pcr'
alias npmw='npm run dev'

# Start web, worker, scheduler and the frontend watcher together (Procfile.dev).
alias cfbup='/workspace/scripts/cfbup.sh'

# Or run the app processes one terminal each (docs/codespaces.md). They go
# through the entrypoint so the stat seed and first-admin setup run too.
alias cfbweb='uv run python -m config.entrypoint runserver'
alias cfbworker='uv run python -m config.entrypoint worker'
alias cfbscheduler='uv run python -m config.entrypoint scheduler'

# Drop and recreate the dev database, migrate, and run the startup hooks so the
# first-admin setup (or ADMIN_USERNAME/PASSWORD) is ready. Stop the app first.
cfbresetdb() {
    psql "postgres://postgres:postgres@postgres:5432/postgres" \
        -c 'DROP DATABASE IF EXISTS cfb WITH (FORCE)' -c 'CREATE DATABASE cfb' \
        && uv run python manage.py migrate --noinput \
        && uv run python manage.py run_startup_hooks
}

# Codespaces serves forwarded ports over https at a generated name, so Django's
# host and CSRF checks need that address (docs/base-url.md).
if [ -n "${CODESPACE_NAME:-}" ]; then
    export APP_BASE_URL="https://${CODESPACE_NAME}-8000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
fi
