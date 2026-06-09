"""Travel Catalog MCP client boundary.

Only path to authorized catalog data. The interface deliberately mirrors
``mcp_tool_call.v1`` from TA-002 so the audit row is built from the call
result rather than reconstructed.

Two clients implement :class:`CatalogMcpClient`:

- :class:`InMemoryMcpClient` (default in tests / docker without catalog).
- :class:`HttpCatalogMcpClient` (real catalog over HTTP — selected via
  ``CATALOG_MCP_TRANSPORT=http``).
"""

from agent_api.mcp.http_client import HttpCatalogMcpClient
from agent_api.mcp.interface import (
    CatalogMcpClient,
    McpToolCallRecord,
    McpToolError,
    McpToolTimeout,
    McpToolUnavailable,
    get_mcp_client,
)
from agent_api.mcp.mock import InMemoryMcpClient

__all__ = [
    "CatalogMcpClient",
    "HttpCatalogMcpClient",
    "InMemoryMcpClient",
    "McpToolCallRecord",
    "McpToolError",
    "McpToolTimeout",
    "McpToolUnavailable",
    "get_mcp_client",
]
