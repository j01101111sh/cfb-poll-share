FROM ghcr.io/astral-sh/uv:python3.14-trixie

RUN apt-get update && apt-get install -y --no-install-recommends \
    gettext \
    git \
    git-lfs \
    libpq-dev \
    locales \
    postgresql-client \
    vim \
    && echo "en_US.UTF-8 UTF-8" > /etc/locale.gen \
    && locale-gen \
    && rm -rf /var/lib/apt/lists/*

ENV LANG=en_US.UTF-8 \
    LANGUAGE=en_US:en

COPY .devcontainer/bash_aliases.sh /tmp/bash_aliases.sh
RUN tail -n +2 /tmp/bash_aliases.sh >> /etc/bash.bashrc && rm /tmp/bash_aliases.sh

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT="/opt/venv" \
    PATH="/opt/venv/bin:$PATH"

RUN mkdir -p /opt/venv && chown 1000:1000 /opt/venv

WORKDIR /workspace
