"""Core models — audit log shared across catalog operations.

`AuditLogEntry` records both admin actions and MCP tool calls (TA-002
`mcp_tool_call.v1` envelope, narrowed to what Catalog needs to persist).
This keeps an authoritative trail inside `catalog_db` regardless of whether
the observability pipeline is up.
"""

from __future__ import annotations

import uuid

from django.db import models


class AuditLogEntry(models.Model):
    """One row per auditable event in Travel Catalog.

    Sources:
      - "mcp_tool"  → MCP dispatcher writes one row per tool call.
      - "admin"     → Django admin save_model hooks.
      - "service"   → service-layer operations not behind MCP.
    """

    class Source(models.TextChoices):
        MCP_TOOL = "mcp_tool", "MCP tool call"
        ADMIN = "admin", "Django admin action"
        SERVICE = "service", "Service-layer operation"

    class Status(models.TextChoices):
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        TIMED_OUT = "timed_out", "Timed out"
        DENIED = "denied", "Denied"
        RATE_LIMITED = "rate_limited", "Rate limited"
        PARTIAL = "partial", "Partial"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    audit_id = models.CharField(
        max_length=64,
        db_index=True,
        help_text="Cross-service correlation id (mcp_tool_call.audit_id).",
    )
    source = models.CharField(max_length=16, choices=Source.choices)
    event = models.CharField(
        max_length=128,
        help_text="Stable event name, e.g. 'mcp.tool.invoked', 'admin.hotel.changed'.",
    )

    # MCP/conversation correlation — null for admin/service events.
    conversation_id = models.CharField(max_length=64, blank=True, default="")
    turn_id = models.CharField(max_length=64, blank=True, default="")
    tool_call_id = models.CharField(max_length=64, blank=True, default="")
    tool_name = models.CharField(max_length=128, blank=True, default="")
    tool_version = models.CharField(max_length=16, blank=True, default="")

    # Principal that performed the action.
    principal_kind = models.CharField(max_length=32, blank=True, default="")
    principal_id = models.CharField(max_length=128, blank=True, default="")
    scopes = models.JSONField(default=list, blank=True)

    status = models.CharField(max_length=16, choices=Status.choices)
    error_code = models.CharField(max_length=64, blank=True, default="")
    error_message = models.TextField(blank=True, default="")

    started_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)

    # `args` and `result_summary` are bounded JSON. The MCP dispatcher MUST
    # strip provider raw payloads before writing.
    args = models.JSONField(default=dict, blank=True)
    result_summary = models.JSONField(default=dict, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["audit_id"]),
            models.Index(fields=["conversation_id", "turn_id"]),
            models.Index(fields=["tool_name", "started_at"]),
            models.Index(fields=["source", "started_at"]),
        ]
        ordering = ("-started_at",)

    def __str__(self) -> str:  # pragma: no cover - admin string
        return f"{self.source}:{self.event} [{self.status}] {self.audit_id}"
