"""MCP client protocol — Agent API → Travel Catalog tool surface."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from agent_api.mcp.types import (
        FindHotelsLocalInput,
        FindHotelsLocalOutput,
        RefineSearchInput,
        RefineSearchOutput,
        SearchDestinationLiveInput,
        SearchDestinationLiveOutput,
        ShortlistWithPricesInput,
        ShortlistWithPricesOutput,
    )


class McpToolError(Exception):
    """Raised when a 4xx tool call cannot complete normally.

    Maps to ``mcp_tool_call.v1`` ``status = "failed"`` / ``"denied"`` /
    ``"rate_limited"``. Carries an HTTP-flavoured code so the audit row
    keeps a consistent shape across success and failure paths.
    """

    def __init__(self, code: str, message: str, *, retriable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retriable = retriable


class McpToolUnavailable(McpToolError):
    """Raised when the catalog returns 5xx — retriable, transient."""

    def __init__(self, code: str = "catalog_unavailable", message: str = "Catalog MCP 5xx") -> None:
        super().__init__(code, message, retriable=True)


class McpToolTimeout(McpToolError):
    """Raised when the catalog HTTP call times out."""

    def __init__(self, code: str = "catalog_timeout", message: str = "Catalog MCP timeout") -> None:
        super().__init__(code, message, retriable=True)


class AuthPrincipal(BaseModel):
    """Mirrors ``mcp_tool_call.v1#AuthPrincipal``."""

    principal_kind: Literal["service", "customer", "agent"]
    principal_id: str
    scopes: list[str] = Field(default_factory=list)


class McpToolCallRecord(BaseModel):
    """Result of one MCP tool invocation — direct projection of
    ``mcp_tool_call.v1``. Persisted to ``mcp_call_event``."""

    schema_version: Literal["mcp_tool_call.v1"] = "mcp_tool_call.v1"
    tool_call_id: str
    conversation_id: str
    turn_id: str
    audit_id: str
    tool_name: str
    tool_version: str = "v1"
    args_schema_ref: str
    result_schema_ref: str | None = None
    args: dict[str, Any]
    result_summary: dict[str, Any] | None = None
    result_ref: str | None = None
    auth: AuthPrincipal
    status: Literal["succeeded", "failed", "timed_out", "denied", "rate_limited", "partial"]
    started_at: datetime
    completed_at: datetime | None = None
    latency_ms: int | None = None
    cost_usd: float | None = None
    metadata: dict[str, Any] | None = None


class CatalogMcpClient(Protocol):
    """Async MCP client surface.

    The generic :meth:`call_tool` is kept for backward compatibility
    (other call sites still target it); the 4 typed methods are the
    forward-looking surface that :mod:`agent_api.graph.nodes` calls.
    Both shapes return :class:`McpToolCallRecord`-compatible audit data
    via the persistence hook — the typed methods return the parsed
    output model directly so call sites stay strongly typed.
    """

    async def call_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> McpToolCallRecord: ...

    async def find_hotels_local(
        self,
        payload: FindHotelsLocalInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> FindHotelsLocalOutput: ...

    async def shortlist_with_prices(
        self,
        payload: ShortlistWithPricesInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> ShortlistWithPricesOutput: ...

    async def search_destination_live(
        self,
        payload: SearchDestinationLiveInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> SearchDestinationLiveOutput: ...

    async def refine_search(
        self,
        payload: RefineSearchInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> RefineSearchOutput: ...

    async def close(self) -> None: ...


def get_mcp_client() -> CatalogMcpClient:
    """Resolve the configured MCP client.

    Honors ``CATALOG_MCP_TRANSPORT`` (``mock`` | ``http``). Defaults to
    ``mock`` so docker-compose stays self-contained when the catalog
    service is not running yet.
    """

    from agent_api.config import get_catalog_mcp_settings
    from agent_api.mcp.mock import InMemoryMcpClient

    settings = get_catalog_mcp_settings()
    if settings.transport == "http":
        from agent_api.mcp.http_client import HttpCatalogMcpClient

        return HttpCatalogMcpClient(settings=settings)
    return InMemoryMcpClient()
