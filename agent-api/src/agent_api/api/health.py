"""Liveness and readiness endpoints.

``/healthz`` has no dependencies and is safe to use as a Kubernetes
liveness probe. ``/readyz`` checks the three downstreams Agent API
depends on (Postgres, Redis, Catalog MCP) and is intended for the
readiness probe / dashboard.

Real probes are stubbed: they return ``"unknown"`` until wired by the
follow-up work item (TA-009 owns the docker-compose contract). The
endpoint shape itself is stable.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel

from agent_api.config import Settings, get_settings

router = APIRouter(tags=["health"])


ProbeStatus = Literal["ok", "degraded", "down", "unknown"]


class HealthResponse(BaseModel):
    """Shape returned by ``GET /healthz``."""

    status: Literal["ok"] = "ok"
    service: str
    version: str
    env: str
    timestamp: datetime


class ReadyComponent(BaseModel):
    name: Literal["database", "redis", "catalog_mcp"]
    status: ProbeStatus
    detail: str | None = None


class ReadyResponse(BaseModel):
    """Shape returned by ``GET /readyz``."""

    status: ProbeStatus
    service: str
    version: str
    components: list[ReadyComponent]
    timestamp: datetime


@router.get(
    "/healthz",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Liveness probe — no dependencies.",
)
async def healthz(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        service=settings.service_name,
        version=settings.service_version,
        env=settings.env,
        timestamp=datetime.now(UTC),
    )


@router.get(
    "/readyz",
    response_model=ReadyResponse,
    summary="Readiness probe — checks DB, Redis, and Catalog MCP.",
)
async def readyz(settings: Settings = Depends(get_settings)) -> ReadyResponse:
    # NOTE: real probes are stubbed pending TA-009 wiring. We deliberately
    # return "unknown" rather than "ok" so dashboards don't show false green.
    components = [
        ReadyComponent(name="database", status="unknown", detail="probe not wired"),
        ReadyComponent(name="redis", status="unknown", detail="probe not wired"),
        ReadyComponent(name="catalog_mcp", status="unknown", detail="probe not wired"),
    ]
    return ReadyResponse(
        status="unknown",
        service=settings.service_name,
        version=settings.service_version,
        components=components,
        timestamp=datetime.now(UTC),
    )
