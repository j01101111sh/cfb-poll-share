#! /bin/bash

alias dj='uv run python manage.py'
alias pcr='uv run pre-commit run'
alias ll='ls -al'
alias djr='dj runserver'
alias djt='uv run pytest'
alias djc='dj collectstatic --noinput'
alias djmm='dj makemigrations'
alias djm='dj migrate'
alias prunelocal="git fetch --prune && git branch -vv | grep ': gone]' | awk '{print \$1}' | xargs git branch -D"
alias gac='git add . && pcr'
alias npmw='npm run dev'

# Codespaces serves forwarded ports over https at a generated name, so Django's
# host and CSRF checks need that address (docs/base-url.md).
if [ -n "${CODESPACE_NAME:-}" ]; then
    export APP_BASE_URL="https://${CODESPACE_NAME}-8000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
fi
