"""DRAFT — proposal under TA-002.

MCP Tool Call metadata.

Every call from Agent API into a Travel Catalog MCP tool produces one of
these records. Used for audit, observability, and conversation replay.

Naming: mcp_tool_call.v1
Status: proposal (not adopted)
Consumers: Agent API (writes), observability pipeline (reads), Human
  Agent UI (audit view).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from observability import TokenUsage


class ToolCallStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    DENIED = "denied"        # auth / policy denial
    RATE_LIMITED = "rate_limited"
    PARTIAL = "partial"      # returned results with warnings


class AuthPrincipal(BaseModel):
    """Identity attached to an MCP call. The Agent API exchanges its
    own service identity (and, where consented, the customer principal)
    for an MCP-scoped token via the Catalog auth flow."""

    principal_kind: str  # "service" | "customer" | "agent"
    principal_id: str    # opaque id
    scopes: list[str] = Field(default_factory=list)


class ToolError(BaseModel):
    code: str           # machine-readable, e.g. "provider_timeout"
    message: str        # human-readable
    retriable: bool = False


class McpToolCall(BaseModel):
    schema_version: str = Field(default="mcp_tool_call.v1", frozen=True)

    tool_call_id: str
    conversation_id: str
    turn_id: str
    audit_id: str = Field(
        description=(
            "Cross-service correlation id (also injected into Catalog logs/traces). "
            "Used to join Agent + Catalog + provider traces in observability."
        )
    )

    tool_name: str = Field(
        description=(
            "Fully qualified tool name, e.g. 'catalog.search_hotels'. "
            "Maps to a versioned MCP tool definition."
        )
    )
    tool_version: str = Field(default="v1")
    args_schema_ref: str = Field(
        description=(
            "Reference to the JSON-schema for the input arguments, e.g. "
            "'json-schema/catalog_search_request.json#/$defs/HotelSearchCriteria'."
        )
    )
    result_schema_ref: Optional[str] = None

    # Args / result are stored as JSON. Raw provider payloads MUST NOT
    # leak here — store a reference instead (see CatalogOffer.provider_meta).
    args: dict[str, Any]
    result_summary: Optional[dict[str, Any]] = Field(
        default=None,
        description=(
            "Compact, schema-validated summary of the result. The full result "
            "stream is referenced via result_ref to avoid bloat."
        ),
    )
    result_ref: Optional[str] = None

    auth: AuthPrincipal
    status: ToolCallStatus
    error: Optional[ToolError] = None

    # Timing.
    started_at: datetime
    completed_at: Optional[datetime] = None
    latency_ms: Optional[int] = Field(default=None, ge=0)

    # Cost accounting. token_usage applies when the tool ran an LLM
    # internally; cost_usd is the dollarized cost (LLM + provider call).
    token_usage: Optional[TokenUsage] = None
    cost_usd: Optional[float] = Field(default=None, ge=0)

    # Free-form per-tool metadata (e.g. provider name, cache hit ratio).
    metadata: Optional[dict[str, Any]] = None
