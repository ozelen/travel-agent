"""DRAFT — proposal under TA-002.

Catalog Search Request / Offer — normalized cross-service surface for
hotels and flights. NOT raw provider data.

Naming: catalog_search.v1, catalog_offer.v1
Status: proposal (not adopted)
Consumers: Agent API (callers via MCP), Travel Catalog (server side of
  MCP tools), Chat Widget (offer display payload).

Hard rule: Travel Catalog provider adapters convert raw provider payloads
INTO these shapes. The provider-specific fields are dropped or moved
under `provider_meta` (provider-name + opaque ref); no consumer outside
Travel Catalog reads `provider_meta`.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from trip_intent import Budget, DateRange, Location, Traveler


# --- request -------------------------------------------------------------


class CatalogProduct(str, Enum):
    HOTEL = "hotel"
    FLIGHT = "flight"
    PACKAGE = "package"


class HotelSearchCriteria(BaseModel):
    destination: Location
    check_in: date
    check_out: date
    travelers: list[Traveler] = Field(default_factory=list)
    rooms: int = Field(default=1, ge=1)
    hotel_class_min: Optional[int] = Field(default=None, ge=1, le=5)
    board_basis: Optional[str] = None
    budget: Optional[Budget] = None
    must_be_refundable: Optional[bool] = None


class FlightSearchCriteria(BaseModel):
    origin: Location
    destination: Location
    dates: DateRange
    is_round_trip: bool = True
    travelers: list[Traveler] = Field(default_factory=list)
    cabin_class: Optional[str] = None  # economy / premium / business / first
    direct_only: bool = False
    preferred_airlines: list[str] = Field(default_factory=list)
    budget: Optional[Budget] = None


class CatalogSearchRequest(BaseModel):
    schema_version: str = Field(default="catalog_search.v1", frozen=True)

    request_id: str
    product: CatalogProduct
    locale: str = Field(default="en", description="BCP-47 for display fields.")
    currency: str = Field(default="USD", description="ISO-4217 for prices.")

    hotel: Optional[HotelSearchCriteria] = None
    flight: Optional[FlightSearchCriteria] = None

    # Limit/sort/freshness hints.
    max_results: int = Field(default=20, ge=1, le=200)
    sort: str = Field(default="recommended")  # recommended | price | rating | duration
    max_age_seconds: Optional[int] = Field(
        default=None,
        description="Max acceptable cache age. None = server default.",
    )


# --- offer ---------------------------------------------------------------


class Price(BaseModel):
    amount: float = Field(ge=0)
    currency: str  # ISO-4217
    per: str = Field(default="total")  # total | per_person | per_night
    is_indicative: bool = Field(
        default=False,
        description=(
            "True when this is a cache-derived/estimated price and not a "
            "live quote. UI MUST NOT present as guaranteed."
        ),
    )


class Freshness(BaseModel):
    captured_at: datetime
    expires_at: Optional[datetime] = None
    source_kind: str = Field(
        description="'live' | 'cache' | 'static'. Used by UI staleness rules.",
    )


class HotelOffer(BaseModel):
    offer_id: str
    name: str
    location: Location
    hotel_class: Optional[int] = Field(default=None, ge=1, le=5)
    board_basis: Optional[str] = None
    check_in: date
    check_out: date
    rooms: int = 1
    price: Price
    refundable: Optional[bool] = None
    amenities: list[str] = Field(default_factory=list)
    rating: Optional[float] = Field(default=None, ge=0, le=5)
    description_short: Optional[str] = None  # localized to request.locale
    image_urls: list[str] = Field(default_factory=list)


class FlightSegment(BaseModel):
    carrier: str  # IATA airline code
    flight_number: str
    departure_airport: str  # IATA
    arrival_airport: str  # IATA
    departure_time: datetime
    arrival_time: datetime
    cabin_class: Optional[str] = None
    baggage_included: Optional[bool] = None


class FlightOffer(BaseModel):
    offer_id: str
    segments_outbound: list[FlightSegment]
    segments_return: Optional[list[FlightSegment]] = None
    travelers_count: int = Field(ge=1)
    price: Price
    refundable: Optional[bool] = None
    fare_brand: Optional[str] = None


class ProviderMeta(BaseModel):
    """Catalog-internal pointer back to the raw provider record. Consumers
    outside Travel Catalog MUST treat this as opaque."""

    provider: str  # e.g. "amadeus"
    provider_offer_id: str
    raw_payload_ref: Optional[str] = Field(
        default=None,
        description="Storage ref (S3 key, etc.) for the raw provider payload — "
        "not the payload itself.",
    )


class CatalogOffer(BaseModel):
    """Union-wrapper offer used in CatalogSearchResponse."""

    schema_version: str = Field(default="catalog_offer.v1", frozen=True)

    offer_id: str
    product: CatalogProduct
    hotel: Optional[HotelOffer] = None
    flight: Optional[FlightOffer] = None

    freshness: Freshness
    provider_meta: ProviderMeta


class CatalogSearchWarning(BaseModel):
    code: str  # "stale_cache" | "provider_unavailable" | "partial_results"
    message: str  # human-readable, localized to request.locale


class CatalogSearchResponse(BaseModel):
    schema_version: str = Field(default="catalog_search.v1", frozen=True)

    request_id: str
    offers: list[CatalogOffer] = Field(default_factory=list)
    warnings: list[CatalogSearchWarning] = Field(default_factory=list)
    total_available: Optional[int] = None
    served_from: str = Field(
        description="'live' | 'cache' | 'mixed' — overall response posture.",
    )
    extras: Optional[dict[str, Any]] = None
