"""Audit log admin — strictly read-only."""

from __future__ import annotations

from django.contrib import admin

from .models import AuditLogEntry


@admin.register(AuditLogEntry)
class AuditLogEntryAdmin(admin.ModelAdmin):
    list_display = (
        "started_at",
        "source",
        "event",
        "tool_name",
        "status",
        "principal_kind",
        "principal_id",
        "audit_id",
    )
    list_filter = ("source", "status", "tool_name")
    search_fields = (
        "audit_id",
        "tool_call_id",
        "conversation_id",
        "principal_id",
        "event",
    )
    readonly_fields = tuple(f.name for f in AuditLogEntry._meta.fields)
    ordering = ("-started_at",)

    def has_add_permission(self, request, obj=None):  # type: ignore[override]
        return False

    def has_change_permission(self, request, obj=None):  # type: ignore[override]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[override]
        return False
