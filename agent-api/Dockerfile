# Agent API — multi-stage uv-based image.
# Builder stage installs deps into a virtualenv; runtime stage copies it
# alongside the application source. The image runs uvicorn on port 8000.

# --- Builder ----------------------------------------------------------------
FROM python:3.12-slim AS builder

ENV UV_LINK_MODE=copy \
    UV_NO_INSTALLER_METADATA=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install uv (pinned via official installer image hash in CI; here we use pip
# bootstrap for clarity — TA-009 will pin the exact version).
RUN pip install --no-cache-dir uv

WORKDIR /app

# Cache dependency resolution: copy lock + manifest first.
# README.md is referenced by pyproject.toml's `readme = ...` field and must
# exist for hatchling to build the project wheel.
COPY pyproject.toml uv.lock* README.md ./
RUN uv sync --frozen --no-install-project --no-dev || uv sync --no-install-project --no-dev

# Copy source and install the project itself.
COPY src ./src
RUN uv sync --no-dev

# --- Runtime ----------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:${PATH}"

# Non-root user for runtime.
RUN groupadd --system app && useradd --system --gid app --home /app app

WORKDIR /app

COPY --from=builder --chown=app:app /app/.venv ./.venv
COPY --from=builder --chown=app:app /app/src ./src
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app pyproject.toml alembic.ini ./

USER app

EXPOSE 8000

# Healthcheck probes the no-deps endpoint.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import httpx,sys; sys.exit(0 if httpx.get('http://127.0.0.1:8000/healthz').status_code==200 else 1)"

CMD ["uvicorn", "agent_api.app:app", "--host", "0.0.0.0", "--port", "8000"]
