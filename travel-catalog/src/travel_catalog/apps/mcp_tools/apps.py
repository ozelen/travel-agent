from __future__ import annotations

from django.apps import AppConfig


class McpToolsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "travel_catalog.apps.mcp_tools"
    label = "mcp_tools"
    verbose_name = "MCP Tools"
