"""FastAPI application factory and ASGI entrypoint.

Run locally with::

    uv run uvicorn agent_api.app:app --reload --port 8000

The module-level ``app`` is what uvicorn / the Dockerfile import.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from agent_api.api import conversations, health, messages, sse, users, voice
from agent_api.config import get_settings
from agent_api.observability.logging import configure_logging
from agent_api.observability.tracing import configure_tracing


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Startup / shutdown wiring.

    Real wiring (DB pool, Redis pool, MCP client warmup) lands in TA-009 /
    follow-ups; here we only initialize logging + tracing so the app starts
    cleanly and tests stay deterministic.
    """

    settings = get_settings()
    configure_logging(settings)
    configure_tracing(settings)
    yield


def create_app() -> FastAPI:
    """Application factory — useful for tests that want a fresh app."""

    settings = get_settings()
    app = FastAPI(
        title="Tour Agent — Agent API",
        version=settings.service_version,
        description=(
            "Thin conversation orchestrator. Owns chat boundaries, LangGraph flow, "
            "LLM calls, short-lived memory, and Travel Catalog MCP tool calls."
        ),
        lifespan=lifespan,
    )

    app.include_router(health.router)
    app.include_router(conversations.router)
    app.include_router(messages.router)
    app.include_router(sse.router)
    app.include_router(voice.router)
    app.include_router(users.router)

    return app


app: FastAPI = create_app()
