"""Internal protocol the MCP hotels-search tools talk to.

This file is the contract between two parallel work streams:

* MCP layer (this app) — calls the methods declared here through whatever
  implementation is registered in Django settings as
  ``CATALOG_HOTELS_SEARCH_CLIENT``. Tests use ``InMemoryHotelsSearchClient``.
* IRIX integration (``travel_catalog/integrations/irix/``) — implements
  this protocol on top of the real IRIX Hotels API. Owns OAuth, the
  srk/token handshake, retries, rate-limit handling.

Keep this module **provider-neutral**. Adding a second provider should
mean implementing the protocol again, not touching the MCP layer.

All inputs and outputs are plain dataclasses (dict-friendly for JSON
serialization at the MCP boundary). Pydantic validation happens one
level up in ``mcp_tools/schemas.py`` against
``docs/contracts/json-schema/mcp_hotel_tools.json``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, Protocol, TypedDict

# --- input / output dataclasses ------------------------------------------


class Geofence(TypedDict):
    latitude: float
    longitude: float
    radius_km: float


class DestinationInput(TypedDict, total=False):
    """Exactly one of these keys is present. Mirrors the JSON contract."""

    accommodation: list[str]            # list of hotel natural keys "irix:hotel:<id>"
    city: dict                          # {"natural_key": "irix:city:<id>"}
    location: dict                      # {"natural_key": "irix:location:<id>"}
    region: dict                        # {"natural_key": "irix:region:<id>"}
    geofence: Geofence


class RoomOccupancy(TypedDict, total=False):
    adults: int
    children_ages: list[int]


class OccupancyInput(TypedDict, total=False):
    leader_nationality_iso: str         # ISO 3166-1 alpha-2 — provider impl resolves to provider id
    rooms: list[RoomOccupancy]
    complete_offers_only: bool


@dataclass(frozen=True)
class SearchRequest:
    """Shape passed to ``start_search``."""

    destination: DestinationInput
    check_in: date
    check_out: date
    occupancy: OccupancyInput
    currency: str = "USD"
    language: str = "en_GB"
    selling_channel: str = "B2B"
    timeout_seconds: int = 20


@dataclass(frozen=True)
class ShortlistRequest:
    """Shape passed to ``shortlist``. Accommodation-only search."""

    hotel_provider_ids: list[str]       # IRIX numeric ids as strings (extracted from natural keys)
    check_in: date
    check_out: date
    occupancy: OccupancyInput
    currency: str = "USD"
    language: str = "en_GB"
    selling_channel: str = "B2B"
    timeout_seconds: int = 15
    available_only: bool = True


@dataclass(frozen=True)
class RefinedFilters:
    price_min: float | None = None
    price_max: float | None = None
    geofence: Geofence | None = None
    facility_ids: list[int] = field(default_factory=list)
    category_ids: list[int] = field(default_factory=list)
    type_ids: list[int] = field(default_factory=list)
    board_basis: list[str] = field(default_factory=list)
    refundable_only: bool = False
    classifications: list[int] = field(default_factory=list)
    name_contains: str | None = None


@dataclass(frozen=True)
class NormalizedOffer:
    """One offer slot the MCP layer turns into a `CatalogOffer` (TA-002 catalog.v1).

    `provider_meta_raw` is the *unstripped* provider envelope (supplier id,
    srk, package tokens) the MCP layer needs for follow-up calls
    (prebook/refine). It MUST be stripped before exiting the MCP tool —
    `_strip_provider_secrets` in `mcp_tools/services.py` already does this.
    """

    hotel_provider_id: str              # numeric IRIX id as string
    hotel_natural_key: str              # "irix:hotel:<id>"
    name: str
    stars: int | None
    address: str | None
    latitude: float | None
    longitude: float | None
    min_price_value: float
    currency: str
    board_basis: list[str]
    refundable: bool
    room_mix: list[dict]                # per-room {code, type, adults, children, price}
    package_token: str | None           # opaque, for refine/prebook only — strip before LLM
    rate_tags: list[str]
    provider_meta_raw: dict[str, Any]   # supplier name, indicative flag, freshness deltas — strip before LLM


@dataclass(frozen=True)
class ShortlistResponse:
    offers: list[NormalizedOffer]
    requested_count: int
    returned_count: int
    no_availability: list[str]          # hotel_provider_ids with zero offers
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SearchRunHandle:
    """Catalog-side handle. The IRIX `srk` lives behind `provider_run_ref`
    and never leaves the integration layer."""

    catalog_run_id: str                 # uuid we mint
    status: Literal["pending", "running", "ready", "stopped", "failed", "expired"]
    progress_percent: int | None
    total_hotels: int | None
    total_offers: int | None
    expires_at: str                     # ISO-8601 UTC
    provider_run_ref: str               # IRIX srk — INTERNAL, do not expose
    provider_tokens: dict[str, str] = field(default_factory=dict)  # {progress, results} — INTERNAL


@dataclass(frozen=True)
class SearchPage:
    offers: list[NormalizedOffer]
    page: int
    page_size: int
    total: int
    has_more: bool


# --- the protocol -------------------------------------------------------


class HotelsSearchClient(Protocol):
    """Provider-side interface.

    Implementations:
    * ``travel_catalog.integrations.irix.HotelsSearchClient`` — real IRIX.
    * ``InMemoryHotelsSearchClient`` (this module) — for tests + the
      MCP layer's contract tests before IRIX integration lands.
    """

    def shortlist(self, req: ShortlistRequest) -> ShortlistResponse:
        """Sync search for a known hotel id list (max 200). Wraps
        ``POST /hotels/v1/search/sync`` in the IRIX impl."""

    def start_search(self, req: SearchRequest) -> SearchRunHandle:
        """Async destination search start. Wraps
        ``POST /hotels/v1/search/start`` in the IRIX impl. Returns
        immediately with a handle the caller polls via ``poll_search``."""

    def poll_search(self, handle: SearchRunHandle) -> SearchRunHandle:
        """Refresh status of an async search. Wraps
        ``GET /hotels/v1/search/progress?srk=&token=``."""

    def get_results(
        self,
        handle: SearchRunHandle,
        *,
        filters: RefinedFilters | None,
        sort: str = "price",
        page: int = 1,
        page_size: int = 20,
        currency: str = "USD",
    ) -> SearchPage:
        """Paged + filtered results for a (ready) handle. Wraps
        ``GET /hotels/v1/search/results/{srk}``. Filter parameters map
        1:1 to the IRIX query-string filters."""


# --- in-memory implementation (for tests / pre-IRIX MCP layer) ----------


class InMemoryHotelsSearchClient:
    """Deterministic stub. Returns hand-crafted offers for fixed hotel ids
    so MCP layer tests stay independent of the IRIX integration."""

    def __init__(self, fixtures: dict[str, list[NormalizedOffer]] | None = None) -> None:
        self._fixtures = fixtures or {}

    def shortlist(self, req: ShortlistRequest) -> ShortlistResponse:
        offers: list[NormalizedOffer] = []
        no_avail: list[str] = []
        for pid in req.hotel_provider_ids:
            hits = self._fixtures.get(pid, [])
            if hits:
                offers.extend(hits)
            else:
                no_avail.append(pid)
        return ShortlistResponse(
            offers=offers,
            requested_count=len(req.hotel_provider_ids),
            returned_count=len(offers),
            no_availability=no_avail,
        )

    def start_search(self, req: SearchRequest) -> SearchRunHandle:  # pragma: no cover - stub
        import uuid
        from datetime import UTC, datetime, timedelta

        return SearchRunHandle(
            catalog_run_id=str(uuid.uuid4()),
            status="ready",
            progress_percent=100,
            total_hotels=0,
            total_offers=0,
            expires_at=(datetime.now(UTC) + timedelta(minutes=30)).isoformat(),
            provider_run_ref="in-memory",
            provider_tokens={},
        )

    def poll_search(self, handle: SearchRunHandle) -> SearchRunHandle:  # pragma: no cover - stub
        return handle

    def get_results(  # pragma: no cover - stub
        self,
        handle: SearchRunHandle,
        *,
        filters: RefinedFilters | None,
        sort: str = "price",
        page: int = 1,
        page_size: int = 20,
        currency: str = "USD",
    ) -> SearchPage:
        return SearchPage(offers=[], page=page, page_size=page_size, total=0, has_more=False)
