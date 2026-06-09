# syntax=docker/dockerfile:1.7
# Lean Tour Agent — runs the LangGraph CLI's dev server.
# `langgraph dev` exposes the Agent Protocol (REST + SSE) so we don't ship
# any HTTP code of our own.

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/root/.local/bin:$PATH"

WORKDIR /app

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir uv

COPY pyproject.toml README.md langgraph.json ./
COPY src ./src

# Resolve + install runtime deps + the local package.
RUN uv venv /opt/venv \
 && uv pip install --python /opt/venv/bin/python --no-cache .

ENV PATH="/opt/venv/bin:$PATH"

EXPOSE 8100

HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=4 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8100/ok', timeout=2).status==200 else 1)" || exit 1

# `langgraph dev` boots its own ASGI server. --allow-blocking is needed
# because make_graph() is async and the CLI auto-detects.
CMD ["langgraph", "dev", "--host", "0.0.0.0", "--port", "8100", "--no-browser"]
