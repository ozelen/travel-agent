from __future__ import annotations

from django.contrib import admin

from travel_catalog.apps.destinations.admin import _AuditedAdmin

from .models import ProviderMapping, RouteMapping


@admin.register(ProviderMapping)
class ProviderMappingAdmin(_AuditedAdmin):
    list_display = (
        "provider",
        "target_kind",
        "provider_entity_id",
        "target_catalog_ref",
        "is_active",
        "last_seen_at",
    )
    list_filter = ("provider", "target_kind", "is_active")
    search_fields = ("provider_entity_id", "target_catalog_ref")
    readonly_fields = ("id", "created_at", "updated_at", "provider_attrs")


@admin.register(RouteMapping)
class RouteMappingAdmin(_AuditedAdmin):
    list_display = (
        "provider",
        "origin_airport_iata",
        "destination_airport_iata",
        "is_round_trip_supported",
        "is_active",
        "last_seen_at",
    )
    list_filter = ("provider", "is_active")
    search_fields = ("origin_airport_iata", "destination_airport_iata")
    readonly_fields = ("id",)
