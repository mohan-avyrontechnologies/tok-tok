# The Python half of Tok-Tok: the API and the worker.
#
# One image, two commands. They share every dependency and all of
# `toktok.*` — the worker imports the same models, the same providers and the
# same reminder rules the API does. Two images would mean two things to build,
# two to push, and a standing chance of them drifting a version apart, which
# for a worker writing to the API's tables is a bad way to find out.
#
# Built with uv rather than pip: the lockfile is what makes a deploy
# reproducible, and `--frozen` turns a stale lock into a build failure instead
# of a silently different dependency tree in production.

FROM python:3.12-slim AS base

# `uv` copied from its own image rather than pip-installed, so the builder
# version is pinned along with everything else.
COPY --from=ghcr.io/astral-sh/uv:0.9.7 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# --- dependencies -----------------------------------------------------------
# Manifests first, source second. Dependencies change far less often than
# code, so this layer survives most rebuilds — the difference between a
# thirty-second deploy and a three-minute one.
#
# The workspace members' manifests have to come along: uv resolves the whole
# workspace, and without them it cannot.
#
# `--all-packages` is the load-bearing flag. The root project declares no
# dependencies of its own — it exists to hold the workspace together — so a
# plain `uv sync` installs precisely nothing and still exits 0. The image
# builds, and then fails on `import socketio` the first time it runs.
COPY pyproject.toml uv.lock ./
COPY services/api/pyproject.toml services/api/
COPY services/worker/pyproject.toml services/worker/

RUN uv sync --frozen --no-dev --all-packages --no-install-workspace

# --- source -----------------------------------------------------------------
COPY alembic.ini ./
COPY infra/alembic infra/alembic
COPY scripts scripts
COPY services services

# Now the workspace packages themselves, against the dependency layer above.
RUN uv sync --frozen --no-dev --all-packages

# Both processes need to import `toktok` and `toktok_worker` without being
# installed as scripts.
ENV PYTHONPATH=/app/services/api:/app/services/worker

# Overridden per service in render.yaml. The default is the API, because an
# image that starts a worker when you expected a web server is a confusing
# thing to debug.
EXPOSE 8000
CMD ["sh", "-c", "python scripts/prestart.py && exec uvicorn toktok.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
