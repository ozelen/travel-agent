"""Admin registrations for the reference-data tables.

These are loader-managed tables — admin edits are override-only and
audited via the shared ``_AuditedAdmin`` mixin from
``destinations.admin``. Provider/natural_key/freshness/loaded_at are
read-only because they are part of the upsert contract with the
ingestion loader.
"""

from __future__ import annotations

from django.contrib import admin

from travel_catalog.apps.destinations.admin import _AuditedAdmin

from .models import (
    Airline,
    CatalogOfferSnapshot,
    CatalogSearchRun,
    City,
    Country,
    Hotel,
    Language,
    Location,
    Nationality,
    Region,
)

_READONLY_COMMON = ("provider", "natural_key", "freshness", "loaded_at")


@admin.register(Country)
class CountryAdmin(_AuditedAdmin):
    list_display = ("iso", "name", "provider", "natural_key", "loaded_at")
    list_filter = ("provider",)
    search_fields = ("iso", "name", "natural_key")
    readonly_fields = _READONLY_COMMON


@admin.register(Nationality)
class NationalityAdmin(_AuditedAdmin):
    list_display = ("iso", "name", "provider", "natural_key", "loaded_at")
    list_filter = ("provider",)
    search_fields = ("iso", "name", "natural_key")
    readonly_fields = _READONLY_COMMON


@admin.register(Language)
class LanguageAdmin(_AuditedAdmin):
    list_display = ("code", "name", "provider", "natural_key", "loaded_at")
    list_filter = ("provider",)
    search_fields = ("code", "name", "natural_key")
    readonly_fields = _READONLY_COMMON


@admin.register(City)
class CityAdmin(_AuditedAdmin):
    list_display = (
        "name",
        "code",
        "country_natural_key",
        "provider",
        "natural_key",
        "loaded_at",
    )
    list_filter = ("provider",)
    search_fields = ("name", "code", "natural_key", "country_natural_key")
    readonly_fields = _READONLY_COMMON


@admin.register(Location)
class LocationAdmin(_AuditedAdmin):
    list_display = (
        "name",
        "type",
        "code",
        "city_natural_key",
        "provider",
        "natural_key",
        "loaded_at",
    )
    list_filter = ("provider", "type")
    search_fields = ("name", "code", "natural_key", "city_natural_key")
    readonly_fields = _READONLY_COMMON


@admin.register(Region)
class RegionAdmin(_AuditedAdmin):
    list_display = (
        "name",
        "country_natural_key",
        "provider",
        "natural_key",
        "loaded_at",
    )
    list_filter = ("provider",)
    search_fields = ("name", "natural_key", "country_natural_key")
    readonly_fields = _READONLY_COMMON


@admin.register(Airline)
class AirlineAdmin(_AuditedAdmin):
    list_display = ("iata", "name", "provider", "natural_key", "loaded_at")
    list_filter = ("provider",)
    search_fields = ("iata", "name", "natural_key")
    readonly_fields = _READONLY_COMMON


@admin.register(Hotel)
class HotelAdmin(_AuditedAdmin):
    list_display = (
        "name",
        "city_natural_key",
        "country_natural_key",
        "hotel_class",
        "provider",
        "natural_key",
        "loaded_at",
    )
    list_filter = ("provider", "hotel_class", "recommended", "special_deal")
    search_fields = (
        "name",
        "natural_key",
        "city_natural_key",
        "country_natural_key",
        "address",
    )
    readonly_fields = _READONLY_COMMON


# --- catalog search runs / offer snapshots -------------------------------
#
# Both tables are written by the MCP layer (not the ingestion loader)
# but live in this app so the ORM access seam stays in one place.
# Provider secrets are exposed in admin so operators can debug a stuck
# run, but the entire view is read-only and protected by Django's
# staff/superuser permissions; the MCP boundary still scrubs them.


@admin.register(CatalogSearchRun)
class CatalogSearchRunAdmin(_AuditedAdmin):
    list_display = (
        "catalog_run_id",
        "provider",
        "status",
        "fingerprint",
        "progress_percent",
        "total_hotels",
        "total_offers",
        "started_at",
        "expires_at",
    )
    list_filter = ("provider", "status")
    search_fields = (
        "catalog_run_id",
        "fingerprint",
        "provider_run_ref",
    )
    readonly_fields = (
        "catalog_run_id",
        "provider",
        "fingerprint",
        "provider_run_ref",
        "provider_tokens_json",
        "started_at",
        "finished_at",
        "expires_at",
    )


@admin.register(CatalogOfferSnapshot)
class CatalogOfferSnapshotAdmin(_AuditedAdmin):
    list_display = (
        "natural_key",
        "provider",
        "hotel_natural_key",
        "currency",
        "min_price_value",
        "board_basis",
        "refundable",
        "loaded_at",
        "expires_at",
    )
    list_filter = ("provider", "currency", "board_basis", "refundable")
    search_fields = (
        "natural_key",
        "hotel_natural_key",
        "fingerprint",
    )
    readonly_fields = (
        "provider",
        "natural_key",
        "hotel_natural_key",
        "search_run",
        "fingerprint",
        "freshness_json",
        "source_timestamp",
        "loaded_at",
        "expires_at",
    )
