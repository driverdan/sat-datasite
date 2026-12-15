# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base

ARG UID=1000
ARG GID=1000

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv

WORKDIR /app

# Dependencies first, for layer caching.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

# Non-root app user. /data (the app's own data) is created and owned by it; Compose mounts a
# host directory there. /satdump is the mount point of SatDump's output.
RUN groupadd --gid "${GID}" app \
    && useradd --uid "${UID}" --gid "${GID}" --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /data /satdump \
    && chown app:app /data

USER app
EXPOSE 8000

# No image-level HEALTHCHECK: web and ingest define their own in docker-compose.yml.
ENTRYPOINT ["sat-datasite"]
CMD ["web"]
