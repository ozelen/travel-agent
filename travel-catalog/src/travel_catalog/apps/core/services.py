"""Core services — audit log writer and structured logger setup.

Both MCP tools and Django admin call into here; nothing else writes to
`AuditLogEntry` directly.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog

from .models import AuditLogEntry

# --- structured logger ----------------------------------------------------

def get_logger(name: str = "travel_catalog") -> structlog.stdlib.BoundLogger:
    """Return a structlog bound logger configured for the Wave 2 log shape.

    Configuration is idempotent — safe to call from any entrypoint.
    """
    if not structlog.is_configured():  # pragma: no cover - exercised at boot
        structlog.configure(
            processors=[
                structlog.contextvars.merge_contextvars,
                structlog.processors.add_log_level,
                structlog.processors.TimeStamper(fmt="iso", utc=True),
                structlog.processors.StackInfoRenderer(),
                structlog.processors.format_exc_info,
                structlog.processors.JSONRenderer(),
            ],
            wrapper_class=structlog.stdlib.BoundLogger,
            logger_factory=structlog.stdlib.LoggerFactory(),
            cache_logger_on_first_use=True,
        )
        logging.basicConfig(level=logging.INFO, format="%(message)s")
    return structlog.get_logger(name)


# --- audit writer ---------------------------------------------------------


@dataclass(slots=True)
class AuditEvent:
    """In-memory shape passed to `write_audit_event`.

    Mirrors `mcp_tool_call.v1` from TA-002 (subset persisted in Catalog).
    """

    audit_id: str
    source: str
    event: str
    status: str
    started_at: datetime
    completed_at: datetime | None = None
    latency_ms: int | None = None
    conversation_id: str = ""
    turn_id: str = ""
    tool_call_id: str = ""
    tool_name: str = ""
    tool_version: str = ""
    principal_kind: str = ""
    principal_id: str = ""
    scopes: list[str] | None = None
    error_code: str = ""
    error_message: str = ""
    args: dict[str, Any] | None = None
    result_summary: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None


def write_audit_event(event: AuditEvent) -> AuditLogEntry:
    """Persist one audit row and emit a structured log line.

    The MCP dispatcher MUST scrub provider raw payloads before calling this.
    """
    entry = AuditLogEntry.objects.create(
        audit_id=event.audit_id,
        source=event.source,
        event=event.event,
        conversation_id=event.conversation_id,
        turn_id=event.turn_id,
        tool_call_id=event.tool_call_id,
        tool_name=event.tool_name,
        tool_version=event.tool_version,
        principal_kind=event.principal_kind,
        principal_id=event.principal_id,
        scopes=event.scopes or [],
        status=event.status,
        error_code=event.error_code,
        error_message=event.error_message,
        started_at=event.started_at,
        completed_at=event.completed_at,
        latency_ms=event.latency_ms,
        args=event.args or {},
        result_summary=event.result_summary or {},
        metadata=event.metadata or {},
    )
    get_logger("travel_catalog.audit").info(
        event.event,
        audit_id=event.audit_id,
        source=event.source,
        status=event.status,
        tool_name=event.tool_name,
        principal_kind=event.principal_kind,
        principal_id=event.principal_id,
        latency_ms=event.latency_ms,
        conversation_id=event.conversation_id,
        turn_id=event.turn_id,
    )
    return entry


def utc_now() -> datetime:
    return datetime.now(tz=UTC)
