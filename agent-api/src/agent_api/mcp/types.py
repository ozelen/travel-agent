"""Pydantic input/output types for the 4 catalog hotel MCP tools.

Mirrors the JSON Schemas in
``docs/contracts/json-schema/mcp_hotel_tools.json`` (the immutable
contract Agent A also implements). Each tool has a typed ``Input`` /
``Output`` pair, plus the shared sub-shapes (``DestinationInput``,
``OccupancyInput``, ``LocalHotelCandidate``, ``SearchRunState``,
``Freshness``, ``CatalogOffer``).

The contract is the source of truth — these models are an ergonomic
projection so call sites in :mod:`agent_api.graph.nodes` and
:mod:`agent_api.mcp.http_client` can validate at the edges. The
:mod:`tests.contract.test_mcp_tool_schemas` contract test round-trips
sample payloads through the JSON Schema to guarantee they stay aligned.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# --- Shared sub-shapes ------------------------------------------------------


class AccommodationDestination(BaseModel):
    """Destination by explicit hotel natural-key list (≤ 200)."""

    model_config = ConfigDict(extra="forbid")
    accommodation: list[
        Annotated[str, Field(pattern=r"^irix:hotel:[0-9]+$")]
    ] = Field(min_length=1, max_length=200)


class CityRef(BaseModel):
    """City reference by IRIX natural key."""

    model_config = ConfigDict(extra="forbid")
    natural_key: Annotated[str, Field(pattern=r"^irix:city:[0-9]+$")]


class LocationRef(BaseModel):
    """Location reference by IRIX natural key."""

    model_config = ConfigDict(extra="forbid")
    natural_key: Annotated[str, Field(pattern=r"^irix:location:[0-9]+$")]


class RegionRef(BaseModel):
    """Region reference by IRIX natural key."""

    model_config = ConfigDict(extra="forbid")
    natural_key: Annotated[str, Field(pattern=r"^irix:region:[0-9]+$")]


class Geofence(BaseModel):
    """Lat/lon + radius (km) bounding box."""

    model_config = ConfigDict(extra="forbid")
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radius_km: float = Field(gt=0, le=500)


class CityDestination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: CityRef


class LocationDestination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    location: LocationRef


class RegionDestination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    region: RegionRef


class GeofenceDestination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    geofence: Geofence


# ``DestinationInput`` is a oneOf of the 5 wrappers. Pydantic's discriminated
# union is brittle on JSON Schema ``oneOf``; we accept the broader union and
# rely on the JSON Schema validator (``http_client`` + contract test) for the
# negative-acceptance guarantee.
DestinationInput = (
    AccommodationDestination
    | CityDestination
    | LocationDestination
    | RegionDestination
    | GeofenceDestination
)


class Room(BaseModel):
    model_config = ConfigDict(extra="forbid")
    adults: int = Field(ge=1, le=9)
    children_ages: list[int] = Field(default_factory=list)


class OccupancyInput(BaseModel):
    """Travelers + nationality. The tool resolves nationality → IRIX id."""

    model_config = ConfigDict(extra="forbid")
    leader_nationality_iso: Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
    rooms: list[Room] = Field(min_length=1, max_length=5)
    complete_offers_only: bool = False


class Freshness(BaseModel):
    """Cite-of-truth qualifier (live / cache / static)."""

    model_config = ConfigDict(extra="forbid")
    captured_at: datetime
    expires_at: datetime | None = None
    source_kind: Literal["live", "cache", "static"]


class LocalHotelCandidate(BaseModel):
    """One row from ``catalog.find_hotels_local`` — no prices."""

    model_config = ConfigDict(extra="forbid")
    hotel_natural_key: Annotated[str, Field(pattern=r"^irix:hotel:[0-9]+$")]
    name: str
    stars: int | None = None
    country_natural_key: str | None = None
    city_natural_key: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    facility_summary: list[str] = Field(default_factory=list)
    category_summary: list[str] = Field(default_factory=list)
    distance_km: float | None = None


class SearchRunState(BaseModel):
    """Catalog-side handle for an async search (NOT the IRIX srk)."""

    model_config = ConfigDict(extra="forbid")
    search_run_id: str
    status: Literal["pending", "running", "ready", "stopped", "failed", "expired"]
    progress_percent: int | None = None
    total_hotels: int | None = None
    total_offers: int | None = None
    expires_at: datetime | None = None


# CatalogOffer is large and lives in catalog.json; we treat it as opaque dict
# at this boundary. propose_offers_node consumes a small projection of it.
class CatalogOfferProjection(BaseModel):
    """Loose projection of ``catalog.json#/$defs/CatalogOffer``.

    The on-the-wire CatalogOffer is large; we only project the fields the
    propose-offers node ranks on. The JSON Schema validator in the HTTP
    client guarantees the wire shape; this projection is for prompt-side
    ranking and never echoed to the LLM verbatim.
    """

    model_config = ConfigDict(extra="ignore")
    schema_version: Literal["catalog_offer.v1"] = "catalog_offer.v1"
    offer_id: str
    product: Literal["hotel", "flight", "package"]
    hotel: dict[str, Any] | None = None
    flight: dict[str, Any] | None = None
    freshness: Freshness
    provider_meta: dict[str, Any]


# --- Tool: catalog.find_hotels_local ---------------------------------------


class FindHotelsLocalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destination: DestinationInput
    min_class: int | None = Field(default=None, ge=0, le=5)
    max_class: int | None = Field(default=None, ge=0, le=5)
    facility_ids: list[int] | None = None
    category_ids: list[int] | None = None
    name_contains: str | None = Field(default=None, min_length=2)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=200)


class FindHotelsLocalOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidates: list[LocalHotelCandidate]
    page: int
    page_size: int
    total: int
    has_more: bool
    freshness: Freshness | None = None


# --- Tool: catalog.shortlist_with_prices ------------------------------------


class ShortlistWithPricesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hotel_natural_keys: list[
        Annotated[str, Field(pattern=r"^irix:hotel:[0-9]+$")]
    ] = Field(min_length=1, max_length=200)
    check_in: date
    check_out: date
    occupancy: OccupancyInput
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "USD"
    max_price_per_night: float | None = Field(default=None, gt=0)
    board_basis: list[str] | None = None
    refundable_only: bool = False
    timeout_seconds: int = Field(default=15, ge=1, le=60)


class ShortlistWithPricesOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offers: list[CatalogOfferProjection]
    requested_count: int
    returned_count: int
    no_availability: list[str] = Field(default_factory=list)
    cached_hits: int = 0
    live_calls: int = 0
    freshness: Freshness
    warnings: list[str] = Field(default_factory=list)


# --- Tool: catalog.search_destination_live ----------------------------------


class SearchDestinationLiveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destination: DestinationInput
    check_in: date
    check_out: date
    occupancy: OccupancyInput
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "USD"
    language: str = "en_GB"
    wait_for_ready: bool = False
    timeout_seconds: int = Field(default=20, ge=1, le=60)
    sort: Literal["price", "stars", "distance", "recommended"] = "price"


class SearchDestinationLiveOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: SearchRunState
    partial_offers: list[CatalogOfferProjection] = Field(default_factory=list)
    freshness: Freshness | None = None


# --- Tool: catalog.refine_search --------------------------------------------


class PriceRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min: float | None = None
    max: float | None = None


class RefineFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    price_range: PriceRange | None = None
    geofence: Geofence | None = None
    facility_ids: list[int] | None = None
    category_ids: list[int] | None = None
    type_ids: list[int] | None = None
    board_basis: list[str] | None = None
    refundable_only: bool | None = None
    classifications: list[int] | None = None
    name_contains: str | None = Field(default=None, min_length=2)


class RefineSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search_run_id: str
    filters: RefineFilters | None = None
    sort: Literal["price", "stars", "distance", "recommended"] = "price"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class RefineSearchOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offers: list[CatalogOfferProjection]
    page: int
    page_size: int
    total: int
    has_more: bool
    freshness: Freshness | None = None


# --- Offer proposal (downstream) --------------------------------------------


class ProposedOffer(BaseModel):
    """Stripped offer projection emitted by :func:`propose_offers_node`.

    Carries only what the assistant turn needs to render — no
    ``provider_meta``, no ``offer_id``, no internal cost margins.
    """

    model_config = ConfigDict(extra="forbid")
    name: str
    stars: int | None = None
    price_amount: float
    price_currency: str
    price_per: Literal["total", "per_person", "per_night"] = "total"
    is_indicative: bool = False
    refundable: bool | None = None
    board_basis: str | None = None
    freshness_kind: Literal["live", "cache", "static"]


class OfferProposal(BaseModel):
    """Up-to-5 ranked offers ready for the propose-offers prompt."""

    model_config = ConfigDict(extra="forbid")
    offers: list[ProposedOffer] = Field(max_length=5)
    served_from: Literal["live", "cache", "mixed"]
    currency: str
    warnings: list[str] = Field(default_factory=list)


__all__ = [
    "AccommodationDestination",
    "CatalogOfferProjection",
    "CityDestination",
    "CityRef",
    "DestinationInput",
    "FindHotelsLocalInput",
    "FindHotelsLocalOutput",
    "Freshness",
    "Geofence",
    "GeofenceDestination",
    "LocalHotelCandidate",
    "LocationDestination",
    "LocationRef",
    "OccupancyInput",
    "OfferProposal",
    "PriceRange",
    "ProposedOffer",
    "RefineFilters",
    "RefineSearchInput",
    "RefineSearchOutput",
    "RegionDestination",
    "RegionRef",
    "Room",
    "SearchDestinationLiveInput",
    "SearchDestinationLiveOutput",
    "SearchRunState",
    "ShortlistWithPricesInput",
    "ShortlistWithPricesOutput",
]
