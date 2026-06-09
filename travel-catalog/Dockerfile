# syntax=docker/dockerfile:1.7

# ---- Stage 1: uv build env -------------------------------------------------
FROM python:3.12-slim AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1
# Intentionally do NOT set UV_SYSTEM_PYTHON: it would make `uv pip install`
# ignore the /opt/venv we create below and install into the system interpreter,
# leaving the venv empty and the runtime stage missing gunicorn/django.

# Install uv (matches Wave 2 convention: uv-based Python toolchain).
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Copy lock + project metadata first to leverage layer cache.
# README.md is referenced by pyproject.toml's `readme = ...` field and must
# exist for hatchling to build the project wheel.
COPY pyproject.toml uv.lock* README.md ./
COPY src ./src

# Sync into a project venv. --python pins the target interpreter so the
# install lands in /opt/venv regardless of activation state.
RUN uv venv /opt/venv \
 && uv pip install --python /opt/venv/bin/python --no-cache .

# ---- Stage 2: runtime ------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    DJANGO_SETTINGS_MODULE=travel_catalog.settings.prod

# Non-root user.
RUN groupadd --system app && useradd --system --gid app --create-home app

WORKDIR /app

COPY --from=build /opt/venv /opt/venv
COPY --from=build /app/src /app/src
COPY manage.py /app/manage.py

USER app

EXPOSE 8001

# Production-shape entrypoint. For dev, override the command with:
#   uv run python manage.py runserver 0.0.0.0:8001
CMD ["gunicorn", "travel_catalog.wsgi:application", \
     "--bind", "0.0.0.0:8001", \
     "--workers", "2", \
     "--access-logfile", "-", \
     "--error-logfile", "-"]
