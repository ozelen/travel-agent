from __future__ import annotations

from django.contrib import admin

from travel_catalog.apps.core.services import (
    AuditEvent,
    utc_now,
    write_audit_event,
)

from .models import Airline, Airport, Destination


class _AuditedAdmin(admin.ModelAdmin):
    """Mixin: audit-log on save and delete."""

    def save_model(self, request, obj, form, change):  # type: ignore[override]
        super().save_model(request, obj, form, change)
        write_audit_event(
            AuditEvent(
                audit_id=f"admin-{obj.pk}",
                source="admin",
                event=f"admin.{obj._meta.label_lower}.{'changed' if change else 'created'}",
                status="succeeded",
                started_at=utc_now(),
                completed_at=utc_now(),
                principal_kind="agent",
                principal_id=getattr(request.user, "username", "") or "anonymous",
                metadata={"changed_fields": list(form.changed_data) if form else []},
            )
        )

    def delete_model(self, request, obj):  # type: ignore[override]
        super().delete_model(request, obj)
        write_audit_event(
            AuditEvent(
                audit_id=f"admin-del-{obj.pk}",
                source="admin",
                event=f"admin.{obj._meta.label_lower}.deleted",
                status="succeeded",
                started_at=utc_now(),
                completed_at=utc_now(),
                principal_kind="agent",
                principal_id=getattr(request.user, "username", "") or "anonymous",
            )
        )


@admin.register(Destination)
class DestinationAdmin(_AuditedAdmin):
    list_display = ("catalog_ref", "name", "country_code", "city", "region", "is_active")
    list_filter = ("country_code", "is_active")
    search_fields = ("catalog_ref", "name", "city", "region")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Airport)
class AirportAdmin(_AuditedAdmin):
    list_display = ("iata", "name", "country_code", "city", "is_active")
    list_filter = ("country_code", "is_active")
    search_fields = ("iata", "icao", "name", "city")
    readonly_fields = ("id",)


@admin.register(Airline)
class AirlineAdmin(_AuditedAdmin):
    list_display = ("iata", "name", "country_code", "is_active")
    list_filter = ("country_code", "is_active")
    search_fields = ("iata", "icao", "name")
    readonly_fields = ("id",)
