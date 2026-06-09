"""Pydantic I/O schemas for MCP tools.

These are the CATALOG-side mirror of TA-002 `catalog.json` and
`mcp_tool_call.json`. They cross-link to the canonical schema refs
(`args_schema_ref` / `result_schema_ref`) so audit rows can be joined
back to the contract repository.

Skeleton scope: shape-only validation. Field-level cross-validation
(e.g. check_out > check_in) lives here too.

The four ``catalog.<find_hotels_local|shortlist_with_prices|
search_destination_live|refine_search>`` tools mirror the JSON Schema in
``docs/contracts/json-schema/mcp_hotel_tools.json``. The pydantic models
below validate the same constraints; the contract test
``tests/contract/test_mcp_hotel_tools_schemas.py`` round-trips a sample
input/output for each tool against the JSON Schema to keep both sides
in lock-step.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

# Canonical schema refs (TA-002 contracts).
SCHEMA_BASE = "https://travel-agent.ozelen.dev/contracts"
CATALOG_SCHEMA = f"{SCHEMA_BASE}/catalog.v1.json"
MCP_TOOL_CALL_SCHEMA = f"{SCHEMA_BASE}/mcp_tool_call.v1.json"
MCP_HOTEL_TOOLS_SCHEMA = f"{SCHEMA_BASE}/mcp_hotel_tools.v1.json"


# --- shared bits ----------------------------------------------------------


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Price(_Base):
    amount: float = Field(ge=0)
    currency: str
    per: Literal["total", "per_person", "per_night"] = "total"
    is_indicative: bool = False


class Freshness(_Base):
    captured_at: str
    expires_at: str | None = None
    source_kind: Literal["live", "cache", "static"]


class ProviderMetaPublic(_Base):
    """Public projection of TA-002 ProviderMeta — `raw_payload_ref` is NEVER
    included. The MCP layer enforces this defensively even if a service
    forgets to strip it.
    """

    provider: str
    provider_offer_id: str


# --- search_hotels --------------------------------------------------------


class SearchHotelsInput(_Base):
    schema_ref: str = Field(
        default=f"{CATALOG_SCHEMA}#/$defs/CatalogSearchRequest", frozen=True
    )
    destination_catalog_ref: str
    check_in: date
    check_out: date
    travelers_count: int = Field(ge=1, default=1)
    rooms: int = Field(ge=1, default=1)
    hotel_class_min: int | None = Field(default=None, ge=1, le=5)
    must_be_refundable: bool | None = None
    max_results: int = Field(ge=1, le=200, default=20)
    currency: str = "USD"
    locale: str = "en"
    max_age_seconds: int | None = Field(default=None, ge=0)


class CatalogOfferPublic(_Base):
    """Subset of TA-002 CatalogOffer safe to surface to the agent."""

    schema_version: Literal["catalog_offer.v1"] = "catalog_offer.v1"
    offer_id: str
    product: Literal["hotel", "flight", "package"]
    hotel: dict[str, Any] | None = None
    flight: dict[str, Any] | None = None
    freshness: Freshness
    provider_meta: ProviderMetaPublic


class CatalogSearchWarning(_Base):
    code: str
    message: str


class SearchHotelsOutput(_Base):
    schema_ref: str = Field(
        default=f"{CATALOG_SCHEMA}#/$defs/CatalogSearchResponse", frozen=True
    )
    schema_version: Literal["catalog_search.v1"] = "catalog_search.v1"
    request_id: str
    offers: list[CatalogOfferPublic] = Field(default_factory=list)
    warnings: list[CatalogSearchWarning] = Field(default_factory=list)
    total_available: int = 0
    served_from: Literal["live", "cache", "mixed"] = "cache"


# --- search_flights -------------------------------------------------------


class SearchFlightsInput(_Base):
    schema_ref: str = Field(
        default=f"{CATALOG_SCHEMA}#/$defs/FlightSearchCriteria", frozen=True
    )
    origin_iata: str
    destination_iata: str
    departure_date: date
    return_date: date | None = None
    travelers_count: int = Field(ge=1, default=1)
    cabin_class: str | None = None
    direct_only: bool = False
    max_results: int = Field(ge=1, le=200, default=20)
    currency: str = "USD"
    locale: str = "en"


class SearchFlightsOutput(_Base):
    schema_ref: str = Field(
        default=f"{CATALOG_SCHEMA}#/$defs/CatalogSearchResponse", frozen=True
    )
    schema_version: Literal["catalog_search.v1"] = "catalog_search.v1"
    request_id: str
    offers: list[CatalogOfferPublic] = Field(default_factory=list)
    warnings: list[CatalogSearchWarning] = Field(default_factory=list)
    total_available: int = 0
    served_from: Literal["live", "cache", "mixed"] = "cache"


# --- get_destination_details ---------------------------------------------


class GetDestinationDetailsInput(_Base):
    catalog_ref: str
    locale: str = "en"


class GetDestinationDetailsOutput(_Base):
    catalog_ref: str
    name: str
    country_code: str
    region: str
    city: str
    primary_airport_iata: str
    alternate_names: list[str] = Field(default_factory=list)


# --- check_price_freshness -----------------------------------------------


class CheckPriceFreshnessInput(_Base):
    offer_id: str
    max_age_seconds: int | None = Field(default=None, ge=0)


class CheckPriceFreshnessOutput(_Base):
    offer_id: str
    is_fresh: bool
    captured_at: str
    expires_at: str | None = None
    source_kind: Literal["live", "cache", "static"]
    age_seconds: int


# --- create_quote_request ------------------------------------------------


class CreateQuoteRequestInput(_Base):
    offer_id: str
    travelers_count: int = Field(ge=1)
    contact_handle: str = Field(
        description=(
            "Opaque conversation handle (not raw PII). Catalog never sees raw "
            "email/phone — Agent API resolves PII server-side at handoff."
        ),
    )
    notes: str | None = None


class CreateQuoteRequestOutput(_Base):
    quote_request_id: str
    status: Literal["accepted", "queued", "rejected"]
    message: str


# --- handoff_to_human_agent ----------------------------------------------


class HandoffToHumanAgentInput(_Base):
    conversation_id: str
    reason_code: str
    reason_message: str
    priority: Literal["low", "normal", "high"] = "normal"


class HandoffToHumanAgentOutput(_Base):
    handoff_id: str
    status: Literal["accepted", "queued"]
    estimated_wait_seconds: int | None = None


# --- envelope (mcp_tool_call result_summary) ------------------------------


class ToolCallStatus(_Base):
    """Compact result envelope persisted in AuditLogEntry.result_summary.

    Mirrors the TA-002 mcp_tool_call.v1 audit record fields that Catalog is
    responsible for.
    """

    status: Literal[
        "succeeded", "failed", "timed_out", "denied", "rate_limited", "partial"
    ]
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
    latency_ms: int | None = None


# =========================================================================
# catalog.* hotel-search tools (mcp_hotel_tools.v1)
# =========================================================================
#
# These models validate the four catalog.* tool calls against the JSON
# Schema in ``docs/contracts/json-schema/mcp_hotel_tools.json``. The
# patterns below are the same as the contract's `^irix:...` regexes —
# keeping them in sync is the contract test's job.


_NK_HOTEL = re.compile(r"^irix:hotel:[0-9]+$")
_NK_CITY = re.compile(r"^irix:city:[0-9]+$")
_NK_LOCATION = re.compile(r"^irix:location:[0-9]+$")
_NK_REGION = re.compile(r"^irix:region:[0-9]+$")
_ISO_3166_1_A2 = re.compile(r"^[A-Z]{2}$")
_ISO_4217 = re.compile(r"^[A-Z]{3}$")


def _check_pattern(value: str, *, pattern: re.Pattern[str], label: str) -> str:
    if not pattern.fullmatch(value):
        raise ValueError(f"{label} must match {pattern.pattern}, got {value!r}")
    return value


# --- shared destination / occupancy --------------------------------------


class CityRef(_Base):
    natural_key: str

    @field_validator("natural_key")
    @classmethod
    def _validate(cls, v: str) -> str:
        return _check_pattern(v, pattern=_NK_CITY, label="city natural_key")


class LocationRef(_Base):
    natural_key: str

    @field_validator("natural_key")
    @classmethod
    def _validate(cls, v: str) -> str:
        return _check_pattern(v, pattern=_NK_LOCATION, label="location natural_key")


class RegionRef(_Base):
    natural_key: str

    @field_validator("natural_key")
    @classmethod
    def _validate(cls, v: str) -> str:
        return _check_pattern(v, pattern=_NK_REGION, label="region natural_key")


class Geofence(_Base):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radius_km: float = Field(gt=0, le=500)


class DestinationInput(_Base):
    """Exactly one of {accommodation, city, location, region, geofence}."""

    accommodation: list[str] | None = Field(default=None, min_length=1, max_length=200)
    city: CityRef | None = None
    location: LocationRef | None = None
    region: RegionRef | None = None
    geofence: Geofence | None = None

    @field_validator("accommodation")
    @classmethod
    def _validate_acc(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        for nk in v:
            _check_pattern(nk, pattern=_NK_HOTEL, label="hotel natural_key")
        return v

    @model_validator(mode="after")
    def _exactly_one(self) -> DestinationInput:
        present = [
            name
            for name in ("accommodation", "city", "location", "region", "geofence")
            if getattr(self, name) is not None
        ]
        if len(present) != 1:
            raise ValueError(
                "destination must specify exactly one of "
                "accommodation/city/location/region/geofence; got "
                f"{present!r}"
            )
        return self

    @property
    def kind(self) -> str:
        for name in ("accommodation", "city", "location", "region", "geofence"):
            if getattr(self, name) is not None:
                return name
        raise RuntimeError("unreachable — model_validator enforces one-of")


class RoomOccupancy(_Base):
    adults: int = Field(ge=1, le=9)
    children_ages: list[int] = Field(default_factory=list)

    @field_validator("children_ages")
    @classmethod
    def _validate_ages(cls, v: list[int]) -> list[int]:
        for age in v:
            if age < 0 or age > 17:
                raise ValueError(f"child age must be in [0, 17], got {age}")
        return v


class OccupancyInput(_Base):
    leader_nationality_iso: str
    rooms: list[RoomOccupancy] = Field(min_length=1, max_length=5)
    complete_offers_only: bool = False

    @field_validator("leader_nationality_iso")
    @classmethod
    def _validate_iso(cls, v: str) -> str:
        return _check_pattern(v, pattern=_ISO_3166_1_A2, label="leader_nationality_iso")


# --- shared catalog output bits ------------------------------------------


class CatalogPrice(_Base):
    """Mirror of catalog.json#/$defs/Price."""

    amount: float = Field(ge=0)
    currency: str
    per: Literal["total", "per_person", "per_night"] = "total"
    is_indicative: bool = False


class _CatalogOutputBase(_Base):
    """Base for models whose JSON Schema treats absent fields as omitted
    rather than ``null``. The TA-002 ``Freshness``, ``HotelOffer``,
    ``Location`` etc. all follow this convention. Dropping ``None``
    values at serialization time keeps the wire shape contract-clean
    while still letting Python code see explicit ``None``.
    """

    @model_serializer(mode="wrap")
    def _ser(self, handler):  # type: ignore[no-untyped-def]
        data = handler(self)
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if v is not None}
        return data


class CatalogFreshness(_CatalogOutputBase):
    """Mirror of catalog.json#/$defs/Freshness."""

    captured_at: str
    expires_at: str | None = None
    source_kind: Literal["live", "cache", "static"]


class CatalogProviderMeta(_CatalogOutputBase):
    """Mirror of catalog.json#/$defs/ProviderMeta.

    `raw_payload_ref` is intentionally optional and stripped by
    ``_strip_hotels_provider_secrets`` before the offer leaves the tool.
    """

    provider: str
    provider_offer_id: str


class CatalogHotelLocation(_CatalogOutputBase):
    """Loose mirror of trip_intent.Location for hotel offers.

    Kept permissive (extra=allow) because the canonical Location schema
    accepts free-form attributes and we only assert the safe-for-LLM
    subset here.
    """

    model_config = ConfigDict(extra="allow")

    name: str | None = None
    city: str | None = None
    country_code: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class CatalogHotelOffer(_CatalogOutputBase):
    """Mirror of catalog.json#/$defs/HotelOffer."""

    offer_id: str
    name: str
    location: CatalogHotelLocation
    hotel_class: int | None = Field(default=None, ge=1, le=5)
    board_basis: str | None = None
    check_in: date
    check_out: date
    rooms: int = 1
    price: CatalogPrice
    refundable: bool | None = None
    amenities: list[str] = Field(default_factory=list)
    rating: float | None = Field(default=None, ge=0, le=5)
    description_short: str | None = None
    image_urls: list[str] = Field(default_factory=list)


class CatalogOfferModel(_CatalogOutputBase):
    """Mirror of catalog.json#/$defs/CatalogOffer — the wire shape returned by
    the four hotel-search tools. Re-derived locally rather than imported
    from data-ingestion to keep catalog standalone.
    """

    schema_version: Literal["catalog_offer.v1"] = "catalog_offer.v1"
    offer_id: str
    product: Literal["hotel", "flight", "package"]
    hotel: CatalogHotelOffer | None = None
    flight: dict[str, Any] | None = None
    freshness: CatalogFreshness
    provider_meta: CatalogProviderMeta


# --- find_hotels_local ----------------------------------------------------


class FindHotelsLocalInput(_Base):
    destination: DestinationInput
    min_class: int | None = Field(default=None, ge=0, le=5)
    max_class: int | None = Field(default=None, ge=0, le=5)
    facility_ids: list[int] = Field(default_factory=list)
    category_ids: list[int] = Field(default_factory=list)
    name_contains: str | None = Field(default=None, min_length=2)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=200)


class LocalHotelCandidate(_Base):
    hotel_natural_key: str
    name: str
    stars: int | None = Field(default=None, ge=0, le=5)
    country_natural_key: str | None = None
    city_natural_key: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    facility_summary: list[str] = Field(default_factory=list)
    category_summary: list[str] = Field(default_factory=list)
    distance_km: float | None = None

    @field_validator("hotel_natural_key")
    @classmethod
    def _validate(cls, v: str) -> str:
        return _check_pattern(v, pattern=_NK_HOTEL, label="hotel natural_key")


class FindHotelsLocalOutput(_Base):
    candidates: list[LocalHotelCandidate] = Field(default_factory=list)
    page: int
    page_size: int
    total: int
    has_more: bool
    freshness: CatalogFreshness | None = None


# --- shortlist_with_prices -----------------------------------------------


class ShortlistWithPricesInput(_Base):
    hotel_natural_keys: list[str] = Field(min_length=1, max_length=200)
    check_in: date
    check_out: date
    occupancy: OccupancyInput
    currency: str = "USD"
    max_price_per_night: float | None = Field(default=None, gt=0)
    board_basis: list[str] | None = None
    refundable_only: bool = False
    timeout_seconds: int = Field(default=15, ge=1, le=60)

    @field_validator("hotel_natural_keys")
    @classmethod
    def _validate_keys(cls, v: list[str]) -> list[str]:
        for nk in v:
            _check_pattern(nk, pattern=_NK_HOTEL, label="hotel natural_key")
        return v

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, v: str) -> str:
        return _check_pattern(v, pattern=_ISO_4217, label="currency")

    @model_validator(mode="after")
    def _validate_dates(self) -> ShortlistWithPricesInput:
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        return self


class ShortlistWithPricesOutput(_Base):
    offers: list[CatalogOfferModel] = Field(default_factory=list)
    requested_count: int
    returned_count: int
    no_availability: list[str] = Field(default_factory=list)
    cached_hits: int = 0
    live_calls: int = 0
    freshness: CatalogFreshness
    warnings: list[str] = Field(default_factory=list)


# --- search_destination_live ---------------------------------------------


class SearchDestinationLiveInput(_Base):
    destination: DestinationInput
    check_in: date
    check_out: date
    occupancy: OccupancyInput
    currency: str = "USD"
    language: str = "en_GB"
    wait_for_ready: bool = False
    timeout_seconds: int = Field(default=20, ge=1, le=60)
    sort: Literal["price", "stars", "distance", "recommended"] = "price"

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, v: str) -> str:
        return _check_pattern(v, pattern=_ISO_4217, label="currency")

    @model_validator(mode="after")
    def _validate_dates(self) -> SearchDestinationLiveInput:
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        return self


class SearchRunState(_Base):
    """Catalog-side handle. Critically, ``search_run_id`` is the *catalog*
    uuid, NOT the IRIX srk. The srk is stored on the
    ``CatalogSearchRun`` row and never leaves the integration boundary.
    """

    search_run_id: str
    status: Literal["pending", "running", "ready", "stopped", "failed", "expired"]
    progress_percent: int | None = Field(default=None, ge=0, le=100)
    total_hotels: int | None = None
    total_offers: int | None = None
    expires_at: str


class SearchDestinationLiveOutput(_Base):
    run: SearchRunState
    partial_offers: list[CatalogOfferModel] = Field(default_factory=list)
    freshness: CatalogFreshness | None = None


# --- refine_search --------------------------------------------------------


class PriceRange(_Base):
    min: float | None = None
    max: float | None = None


class RefineFilters(_Base):
    price_range: PriceRange | None = None
    geofence: Geofence | None = None
    facility_ids: list[int] = Field(default_factory=list)
    category_ids: list[int] = Field(default_factory=list)
    type_ids: list[int] = Field(default_factory=list)
    board_basis: list[str] = Field(default_factory=list)
    refundable_only: bool = False
    classifications: list[int] = Field(default_factory=list)
    name_contains: str | None = Field(default=None, min_length=2)

    @field_validator("classifications")
    @classmethod
    def _validate_class(cls, v: list[int]) -> list[int]:
        for c in v:
            if c < 1 or c > 5:
                raise ValueError(f"classification must be in [1, 5], got {c}")
        return v


class RefineSearchInput(_Base):
    search_run_id: str
    filters: RefineFilters | None = None
    sort: Literal["price", "stars", "distance", "recommended"] = "price"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class RefineSearchOutput(_Base):
    offers: list[CatalogOfferModel] = Field(default_factory=list)
    page: int
    page_size: int
    total: int
    has_more: bool
    freshness: CatalogFreshness | None = None


# --- find_flights_live (real IRIX flights search) ---------------------------


class FindFlightsLiveInput(_Base):
    """Synchronous real-IRIX flights search.

    Origin / destination are 3-letter IATA airport codes. The MCP-tool
    layer resolves the leader-nationality ISO → IRIX numeric id before
    calling the integration.
    """

    origin_iata: str = Field(min_length=3, max_length=3)
    destination_iata: str = Field(min_length=3, max_length=3)
    depart_date: str = Field(description="ISO date YYYY-MM-DD")
    return_date: str | None = Field(
        default=None, description="ISO date for the return leg; omit for one-way."
    )
    adults: int = Field(default=2, ge=1, le=9)
    children: int = Field(default=0, ge=0, le=8)
    leader_nationality_iso: str = Field(
        default="US",
        min_length=2,
        max_length=2,
        description="ISO 3166-1 alpha-2 (US, GB, DE...).",
    )
    cabin: str = Field(default="economy")
    timeout_seconds: int = Field(default=15, ge=1, le=60)
    max_results: int = Field(default=10, ge=1, le=30)


class FindFlightsFlight(_Base):
    flight_id: str
    carrier: str
    carrier_name: str
    origin: str
    destination: str
    stops: int
    duration_hours: int
    outbound_date: str
    return_date: str | None = None
    cabin: str
    refundable: bool
    price_per_pax_usd: float
    price_total_usd: float


class FindFlightsLiveOutput(_Base):
    flights: list[FindFlightsFlight] = Field(default_factory=list)
    requested_count: int
    returned_count: int
    is_real: bool = True
    warnings: list[str] = Field(default_factory=list)


# --- resolve_destination ----------------------------------------------------
#
# Look up a destination by free-text name. The catalog already indexes every
# IRIX city with both a natural_key (for the hotel-search tools) AND a
# 3-letter ``code`` column (the IATA city code for flights). One lookup
# serves both the flights and the hotels nodes — no more hardcoded tables.


class ResolveDestinationInput(_Base):
    query: str = Field(min_length=1, max_length=120)
    # Optional ISO-3166 alpha-2 to disambiguate when the same name maps to
    # multiple countries (e.g. "Valencia" in Spain vs Venezuela).
    country_iso: str | None = Field(default=None, min_length=2, max_length=2)
    # How many candidates to return (we'll always return at most this many).
    limit: int = Field(default=5, ge=1, le=20)


class ResolvedDestinationCandidate(_Base):
    natural_key: str            # "irix:city:626"
    name: str                   # "BARCELONA"
    iata: str | None = None     # "BCN" (from the catalog `code` column)
    country_natural_key: str    # "irix:country-id:199"
    provider_id: str | None = None


class ResolveDestinationOutput(_Base):
    candidates: list[ResolvedDestinationCandidate] = Field(default_factory=list)
    matched_count: int = 0
