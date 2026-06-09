from __future__ import annotations

from django.contrib import admin

from travel_catalog.apps.destinations.admin import _AuditedAdmin

from .models import Hotel, Room


@admin.register(Hotel)
class HotelAdmin(_AuditedAdmin):
    list_display = (
        "catalog_ref",
        "name",
        "destination",
        "star_rating",
        "rating",
        "brand",
        "is_active",
    )
    list_filter = ("star_rating", "is_active", "brand")
    search_fields = ("catalog_ref", "name", "brand", "destination__city")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Room)
class RoomAdmin(_AuditedAdmin):
    list_display = (
        "hotel",
        "room_type",
        "capacity_adults",
        "capacity_children",
        "is_active",
    )
    list_filter = ("is_active",)
    search_fields = ("hotel__catalog_ref", "room_type")
    readonly_fields = ("id",)
