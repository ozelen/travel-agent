from __future__ import annotations

from django.contrib import admin

from travel_catalog.apps.destinations.admin import _AuditedAdmin

from .models import PriceSnapshot, SearchCache


@admin.register(PriceSnapshot)
class PriceSnapshotAdmin(_AuditedAdmin):
    list_display = (
        "offer_id",
        "hotel",
        "amount",
        "currency",
        "price_per",
        "source_kind",
        "is_indicative",
        "source_timestamp",
        "expires_at",
    )
    list_filter = ("source_kind", "is_indicative", "currency", "provider")
    search_fields = ("offer_id", "provider_offer_id", "hotel__catalog_ref")
    # Internal-only fields are kept read-only to discourage casual edits.
    readonly_fields = (
        "id",
        "loaded_at",
        "raw_payload_ref",
        "internal_cost_amount",
    )


@admin.register(SearchCache)
class SearchCacheAdmin(_AuditedAdmin):
    list_display = ("request_hash", "product", "locale", "currency", "expires_at", "created_at")
    list_filter = ("product", "locale", "currency")
    search_fields = ("request_hash",)
    readonly_fields = ("id", "created_at", "normalized_request", "normalized_response")
