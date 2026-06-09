"""Hotel services — the only entry-point for MCP tools and admin.

Search returns the TA-002 `CatalogSearchResponse` shape (LLM-safe — no
internal cost margins, no raw provider blob). The MCP tool layer must
strip nothing further; this layer already guarantees safety.

This skeleton returns either:
  - cached results from `pricing.SearchCache` when fresh, or
  - an empty result set with a `served_from='cache'` indicator.

Live provider calls land in TA-006 (data-ingestion populates snapshots);
TA-007 wires the full MCP tool surface.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from travel_catalog.apps.destinations.models import Destination
from travel_catalog.apps.pricing.models import PriceSnapshot

from .models import Hotel


@dataclass(slots=True)
class HotelSearchParams:
    destination_catalog_ref: str
    check_in: str  # ISO date
    check_out: str  # ISO date
    travelers_count: int = 1
    rooms: int = 1
    hotel_class_min: int | None = None
    must_be_refundable: bool | None = None
    max_results: int = 20
    currency: str = "USD"
    locale: str = "en"
    max_age_seconds: int | None = None


def _hotel_to_offer_payload(
    hotel: Hotel,
    snapshot: PriceSnapshot | None,
    *,
    check_in: str,
    check_out: str,
    rooms: int,
) -> dict[str, Any]:
    """Build a TA-002 `CatalogOffer.hotel` payload from a Hotel row.

    Strictly omits internal-only fields. `provider_meta.raw_payload_ref` is
    forwarded ONLY if the caller is inside Travel Catalog; the MCP tool
    layer (mcp_tools/services.py) is responsible for the final strip.
    """
    hotel_payload: dict[str, Any] = {
        "offer_id": snapshot.offer_id if snapshot else f"sim_{hotel.catalog_ref}",
        "name": hotel.name,
        "location": {
            "name": hotel.name,
            "country_code": hotel.destination.country_code,
            "region": hotel.destination.region,
            "city": hotel.destination.city,
            "catalog_ref": hotel.catalog_ref,
        },
        "check_in": check_in,
        "check_out": check_out,
        "rooms": rooms,
        "price": {
            "amount": float(snapshot.amount) if snapshot else 0.0,
            "currency": snapshot.currency if snapshot else "USD",
            "per": snapshot.price_per if snapshot else "total",
            "is_indicative": (
                snapshot.is_indicative if snapshot else True
            ),
        },
        "amenities": list(hotel.amenities or []),
        "image_urls": list(hotel.image_urls or []),
    }
    if hotel.star_rating is not None:
        hotel_payload["hotel_class"] = hotel.star_rating
    if hotel.rating is not None:
        hotel_payload["rating"] = float(hotel.rating)
    if hotel.description_short:
        hotel_payload["description_short"] = hotel.description_short
    return hotel_payload


def search_hotels(params: HotelSearchParams) -> dict[str, Any]:
    """Run a catalog hotel search and return a `CatalogSearchResponse` dict.

    Skeleton behavior:
      - Looks up the destination by `catalog_ref`.
      - Pulls hotels under that destination (filtered by class if requested).
      - Pairs each hotel with its latest PriceSnapshot (if any).
      - Returns up to `max_results` offers with freshness metadata.
    """
    destination = Destination.objects.filter(
        catalog_ref=params.destination_catalog_ref, is_active=True
    ).first()

    warnings: list[dict[str, str]] = []
    offers: list[dict[str, Any]] = []
    served_from = "cache"

    if destination is None:
        warnings.append(
            {
                "code": "UNKNOWN_DESTINATION",
                "message": (
                    f"No destination with catalog_ref={params.destination_catalog_ref}"
                ),
            }
        )
        return _empty_response(warnings, served_from)

    qs = Hotel.objects.filter(destination=destination, is_active=True)
    if params.hotel_class_min is not None:
        qs = qs.filter(star_rating__gte=params.hotel_class_min)

    for hotel in qs.select_related("destination")[: params.max_results]:
        snapshot = (
            PriceSnapshot.objects.filter(hotel=hotel, currency=params.currency)
            .order_by("-loaded_at")
            .first()
        )
        offers.append(
            {
                "schema_version": "catalog_offer.v1",
                "offer_id": (
                    snapshot.offer_id if snapshot else f"sim_{hotel.catalog_ref}"
                ),
                "product": "hotel",
                "hotel": _hotel_to_offer_payload(
                    hotel,
                    snapshot,
                    check_in=params.check_in,
                    check_out=params.check_out,
                    rooms=params.rooms,
                ),
                "freshness": _freshness_payload(snapshot),
                "provider_meta": _provider_meta_payload(snapshot),
            }
        )

    return {
        "schema_version": "catalog_search.v1",
        "request_id": "",  # MCP layer injects this from the tool call.
        "offers": offers,
        "warnings": warnings,
        "total_available": len(offers),
        "served_from": served_from,
        "extras": {},
    }


def _empty_response(
    warnings: list[dict[str, str]], served_from: str
) -> dict[str, Any]:
    return {
        "schema_version": "catalog_search.v1",
        "request_id": "",
        "offers": [],
        "warnings": warnings,
        "total_available": 0,
        "served_from": served_from,
        "extras": {},
    }


def _freshness_payload(snapshot: PriceSnapshot | None) -> dict[str, Any]:
    if snapshot is None:
        return {
            "captured_at": _iso(datetime.utcnow()),
            "source_kind": "static",
        }
    payload: dict[str, Any] = {
        "captured_at": _iso(snapshot.source_timestamp),
        "source_kind": snapshot.source_kind,
    }
    if snapshot.expires_at:
        payload["expires_at"] = _iso(snapshot.expires_at)
    return payload


def _provider_meta_payload(snapshot: PriceSnapshot | None) -> dict[str, Any]:
    if snapshot is None:
        # No live provider linkage yet — keep contract satisfied with a
        # sentinel provider so consumers can still parse the offer.
        return {"provider": "catalog_static", "provider_offer_id": ""}
    return {
        "provider": snapshot.provider,
        "provider_offer_id": snapshot.provider_offer_id,
        # raw_payload_ref intentionally omitted — that field is internal-only.
    }


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:

        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat().replace("+00:00", "Z")
