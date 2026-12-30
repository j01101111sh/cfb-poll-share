# syntax=docker/dockerfile:1

# One image runs the web, worker and scheduler roles (see docs/docker.md).
# Stages: `frontend` builds the TypeScript and Tailwind bundle, `python`
# installs the locked dependencies into a virtualenv, and `runtime` copies only
# those two results onto a slim Python base. Node, uv and their caches never
# reach the final image.

ARG PYTHON_VERSION=3.14
ARG NODE_VERSION=24
ARG UV_VERSION=0.11.32
# A dependency group to add to the runtime ones. Empty for the release image;
# compose.dev.yaml sets it to `devserver`.
ARG DEV_GROUP=""

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv


# --- frontend: npm ci and vite build into static/dist/ ----------------------
# The bundle is the same on every platform, so it is always built on the
# builder's own platform, even when cross-building with QEMU.
FROM --platform=$BUILDPLATFORM node:${NODE_VERSION}-slim AS frontend

WORKDIR /src

# Install from the lockfile only, in its own layer so source edits reuse it.
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci --no-audit --no-fund

# Tailwind scans the templates for class names, so the whole tree is copied.
COPY . .
RUN npm run build


# --- python: locked runtime dependencies in /opt/venv -----------------------
FROM python:${PYTHON_VERSION}-slim AS python

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /src

ARG DEV_GROUP

# --frozen installs exactly what uv.lock pins and fails if it is stale.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --frozen --no-dev --no-default-groups --no-install-project \
        ${DEV_GROUP:+--group "${DEV_GROUP}"}


# --- runtime: the image that ships -------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:${PATH}" \
    DJANGO_SETTINGS_MODULE=config.settings.prod \
    WEB_CONCURRENCY=2

# A fixed, unprivileged user with no login shell runs every role.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home \
       --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app

COPY --from=python /opt/venv /opt/venv
COPY . .
COPY --from=frontend /src/static/dist static/dist

# Hash, compress and collect static files now, so containers start without
# writing to disk. The prod settings refuse to load without their required
# variables, so placeholders are passed to this one command only; nothing
# connects to a database or cache here.
RUN SECRET_KEY=collectstatic-build-only \
    APP_BASE_URL=http://localhost:8000 \
    DATABASE_URL=postgres://build@localhost:5432/build \
    REDIS_URL=redis://localhost:6379/0 \
    python manage.py collectstatic --noinput

# Identify the build. Declared this late so a new version or commit does not
# invalidate the layers above. The app shows them in the footer and admin.
ARG APP_VERSION=dev
ARG APP_COMMIT=
ENV APP_VERSION=${APP_VERSION} \
    APP_COMMIT=${APP_COMMIT}

# Generated secret keys live here (E3-02). Mount a named volume at /data so
# they survive container replacement; a new volume starts owned by `app`.
RUN mkdir -m 0700 /data && chown app:app /data

USER app

EXPOSE 8000

# /healthz answers without touching the database (E2-04).
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]

# Every role starts through the entrypoint, which waits for PostgreSQL,
# migrates under an advisory lock, runs the startup hooks and then execs the
# role (E2-02). Compose picks the role with `command: worker` or `scheduler`.
ENTRYPOINT ["python", "-m", "config.entrypoint"]
CMD ["web"]
