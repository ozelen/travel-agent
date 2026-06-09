"""``IrixHotelsSearchClient`` — the public Protocol implementation.

Coordinates: nationality resolution → http call → normalize → return.
Everything provider-specific is contained here; nothing under
``apps/mcp_tools`` ever imports from this module directly (the factory
in :mod:`travel_catalog.integrations` resolves it via dotted-path).
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import structlog

from travel_catalog.apps.mcp_tools.hotels_search_client import (
    NormalizedOffer,
    RefinedFilters,
    SearchPage,
    SearchRequest,
    SearchRunHandle,
    ShortlistRequest,
    ShortlistResponse,
)
from travel_catalog.integrations.irix import endpoints
from travel_catalog.integrations.irix.client import (
    IrixBadRequestError,
    IrixHotelsClient,
)
from travel_catalog.integrations.irix.models_irix import (
    IrixHotelWithOffers,
    IrixSearchStartResponse,
)
from travel_catalog.integrations.irix.nationality_resolver import (
    resolve_iso_to_irix_nationality,
)
from travel_catalog.integrations.irix.normalize import (
    normalize_list_hotel,
    normalize_offer,
)

log = structlog.get_logger(__name__)

# Default expiry when we cannot read it off the JWT.
DEFAULT_HANDLE_TTL = timedelta(minutes=30)

# IRIX status → protocol status. Defensive mapping — we accept both the
# spec values (`IN_PROGRESS`/`COMPLETED`/`ERROR`) AND the lowercase
# variants seen in the wild (some IRIX endpoints reply with
# ``requested``/``started``/``done``/``failed``).
_STATUS_MAP: dict[str, str] = {
    # spec
    "IN_PROGRESS": "running",
    "COMPLETED": "ready",
    "ERROR": "failed",
    # observed lowercase variants
    "requested": "running",
    "started": "running",
    "running": "running",
    "done": "ready",
    "completed": "ready",
    "finished": "ready",
    "stopped": "stopped",
    "failed": "failed",
    "error": "failed",
}


# Protocol sort key → IRIX sortField enum.
_SORT_MAP: dict[str, str] = {
    "price": "price",
    "stars": "stars",
    "distance": "pointOfInterest",  # closest IRIX equivalent
    "recommended": "recommended",
    "name": "name",
    "specialDeal": "specialDeal",
}


def _map_status(raw: str | None) -> str:
    if not raw:
        return "running"
    return _STATUS_MAP.get(raw, _STATUS_MAP.get(raw.upper(), "running"))


def _jwt_exp_iso(token: str | None) -> str | None:
    """Decode the JWT *without verification* to read its ``exp`` claim.

    We never verify — IRIX signs with a secret we don't (and shouldn't)
    have. We only use ``exp`` to set a reasonable expiry on the handle so
    the catalog can short-circuit polls after the token would have died.
    """

    if not token:
        return None
    try:
        decoded = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return None
    exp = decoded.get("exp")
    if not isinstance(exp, int | float):
        return None
    return datetime.fromtimestamp(int(exp), tz=UTC).isoformat()


def _build_occupancy(occupancy: dict[str, Any]) -> dict[str, Any]:
    """Translate the protocol's :class:`OccupancyInput` to IRIX shape.

    ISO leader nationality is resolved against the reference data — a
    miss raises :class:`NationalityResolutionError` to the caller. We do
    NOT silently default to a hardcoded id (DZR's TS impl currently
    hardcodes Iraq=107; we treat that as a known tech-debt note rather
    than a pattern to replicate).
    """

    iso = occupancy.get("leader_nationality_iso") or ""
    leader = resolve_iso_to_irix_nationality(iso)

    rooms_out: list[dict[str, Any]] = []
    for room in occupancy.get("rooms") or []:
        rooms_out.append(
            {
                "adults": int(room.get("adults") or 0),
                "childrenAges": list(room.get("children_ages") or []),
            }
        )

    occ: dict[str, Any] = {"leaderNationality": leader, "rooms": rooms_out}
    if "complete_offers_only" in occupancy:
        occ["completeOffersOnly"] = bool(occupancy["complete_offers_only"])
    return occ


def _extract_hotel_id_from_natural_key(natural_key: str) -> str:
    """``irix:hotel:12345`` → ``"12345"``. Other shapes return as-is."""

    if ":" in natural_key:
        return natural_key.rsplit(":", 1)[-1]
    return natural_key


def _build_destination(destination: dict[str, Any]) -> dict[str, Any]:
    """Protocol ``DestinationInput`` → IRIX ``DestinationSearchInputType``."""

    if "accommodation" in destination:
        ids: list[int] = []
        for raw in destination["accommodation"] or []:
            pid = _extract_hotel_id_from_natural_key(str(raw))
            try:
                ids.append(int(pid))
            except (TypeError, ValueError):
                continue
        return {"accommodation": ids}

    for key in ("city", "location", "region"):
        if key in destination and destination[key]:
            nk = destination[key].get("natural_key", "")
            sub_id = _extract_hotel_id_from_natural_key(str(nk))
            try:
                return {key: {"id": int(sub_id)}}
            except (TypeError, ValueError):
                # Fall back to passing as code when the suffix isn't numeric.
                return {key: {"code": sub_id}}

    if "geofence" in destination and destination["geofence"]:
        geo = destination["geofence"]
        return {
            "geofence": {
                "latitude": float(geo["latitude"]),
                "longitude": float(geo["longitude"]),
                "radius": float(geo["radius_km"]),
            }
        }

    raise ValueError(f"Unsupported destination input: {destination!r}")


def _filters_to_query(
    filters: RefinedFilters | None,
    *,
    sort: str,
    page: int,
    page_size: int,
    currency: str,
) -> dict[str, Any]:
    """Translate :class:`RefinedFilters` + pagination → IRIX query params.

    The IRIX query param names match the spec under
    ``/hotels/v1/search/results/{srk}`` (see ``components/parameters/*``
    in the OpenAPI). httpx serializes dict-of-list params with repeated
    keys, which is what IRIX accepts for list-typed params.
    """

    params: dict[str, Any] = {
        "page": int(page),
        "perPage": int(page_size),
        "sortField": _SORT_MAP.get(sort, "price"),
        "sortOrder": "ASC",
        "currency": currency,
        "includeHotelDetails": 1,
    }

    if filters is None:
        return params

    # Price range — IRIX accepts ``priceRange[min]`` / ``priceRange[max]``.
    if filters.price_min is not None:
        params["priceRange[min]"] = float(filters.price_min)
    if filters.price_max is not None:
        params["priceRange[max]"] = float(filters.price_max)

    if filters.geofence:
        params["geofence[latitude]"] = float(filters.geofence["latitude"])
        params["geofence[longitude]"] = float(filters.geofence["longitude"])
        params["geofence[radius]"] = float(filters.geofence["radius_km"])

    # IRIX expects these as PHP-style bracketed array params (e.g.
    # ``?hotelClassifications[]=4&hotelClassifications[]=5``). Plain
    # repeated-key ``?hotelClassifications=4&hotelClassifications=5`` and
    # single comma-joined values both get rejected with
    # "Invalid value specified. Expected array, string given."
    if filters.facility_ids:
        params["hotelFacilityIds[]"] = [str(i) for i in filters.facility_ids]
    if filters.category_ids:
        params["hotelCategoryIds[]"] = [str(i) for i in filters.category_ids]
    if filters.type_ids:
        params["hotelTypeIds[]"] = [str(i) for i in filters.type_ids]
    if filters.classifications:
        params["hotelClassifications[]"] = [
            str(i) for i in filters.classifications
        ]

    if filters.board_basis:
        params["boardBasis[]"] = list(filters.board_basis)
    if filters.refundable_only:
        params["excludeNonRefundable"] = 1
    if filters.name_contains:
        params["hotelName"] = filters.name_contains

    return params


def _handle_from_start(
    *,
    response: IrixSearchStartResponse,
) -> SearchRunHandle:
    progress_token = response.tokens.progress
    results_token = response.tokens.results

    # Prefer the JWT exp claim (most authoritative); fall back to a
    # 30-min default. We pick the earlier of progress/results exp to be
    # conservative — once either token dies the handle is dead.
    progress_exp = _jwt_exp_iso(progress_token)
    results_exp = _jwt_exp_iso(results_token)
    if progress_exp and results_exp:
        expires_at = min(progress_exp, results_exp)
    else:
        expires_at = (
            progress_exp
            or results_exp
            or (datetime.now(UTC) + DEFAULT_HANDLE_TTL).isoformat()
        )

    return SearchRunHandle(
        catalog_run_id=str(uuid.uuid4()),
        status=_map_status(response.status),
        progress_percent=(
            int(response.progress) if response.progress is not None else 0
        ),
        total_hotels=response.count_hotels,
        total_offers=response.count_offers,
        expires_at=expires_at,
        provider_run_ref=response.srk,
        provider_tokens={"progress": progress_token, "results": results_token},
    )


class IrixHotelsSearchClient:
    """The IRIX implementation of ``HotelsSearchClient``.

    Constructed by :func:`travel_catalog.integrations.get_hotels_search_client`
    once per process. Stateless from a request-isolation standpoint, but
    carries an OAuth token cache + an httpx connection pool inside the
    underlying :class:`IrixHotelsClient`.
    """

    def __init__(self, http_client: IrixHotelsClient | None = None) -> None:
        self._http = http_client or IrixHotelsClient()

    def close(self) -> None:
        self._http.close()

    # ----- shortlist (sync) ---------------------------------------------

    def shortlist(self, req: ShortlistRequest) -> ShortlistResponse:
        """``POST /hotels/v1/search/sync`` — synchronous accommodation search."""

        body = self._build_sync_body(req)
        log.info(
            "irix.hotels.shortlist.request",
            count=len(req.hotel_provider_ids),
            check_in=req.check_in.isoformat(),
            check_out=req.check_out.isoformat(),
        )
        response = endpoints.post_search_sync(self._http, body)

        requested_ids = {str(pid) for pid in req.hotel_provider_ids}
        normalized: list[NormalizedOffer] = []
        no_avail: list[str] = []
        seen_ids: set[str] = set()
        for hotel in response.hotels:
            offer = normalize_offer(hotel, srk=response.srk)
            if offer is None:
                pid = _hotel_id_for_no_avail(hotel)
                if pid:
                    no_avail.append(pid)
                continue
            normalized.append(offer)
            seen_ids.add(offer.hotel_provider_id)

        # Anything the caller asked for that didn't come back at all also
        # counts as unavailable. (IRIX usually echoes every requested id
        # but defends against partial supplier failures.)
        missing = sorted(requested_ids - seen_ids - set(no_avail))
        no_avail.extend(missing)

        return ShortlistResponse(
            offers=normalized,
            requested_count=len(req.hotel_provider_ids),
            returned_count=len(normalized),
            no_availability=no_avail,
        )

    def _build_sync_body(self, req: ShortlistRequest) -> dict[str, Any]:
        accommodation: list[int] = []
        for pid in req.hotel_provider_ids:
            cleaned = _extract_hotel_id_from_natural_key(pid)
            try:
                accommodation.append(int(cleaned))
            except (TypeError, ValueError):
                continue

        body: dict[str, Any] = {
            "accommodation": accommodation,
            "checkIn": req.check_in.isoformat(),
            "checkOut": req.check_out.isoformat(),
            "occupancy": _build_occupancy(dict(req.occupancy)),
            "language": req.language,
            "sellingChannel": req.selling_channel,
            "timeout": req.timeout_seconds,
            "availableOnly": req.available_only,
        }
        return body

    # ----- async destination search -------------------------------------

    def start_search(self, req: SearchRequest) -> SearchRunHandle:
        body = self._build_start_body(req)
        log.info(
            "irix.hotels.start_search.request",
            destination=list(req.destination.keys()),
            check_in=req.check_in.isoformat(),
        )
        response = endpoints.post_search_start(self._http, body)
        return _handle_from_start(response=response)

    def _build_start_body(self, req: SearchRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "destination": _build_destination(dict(req.destination)),
            "checkIn": req.check_in.isoformat(),
            "checkOut": req.check_out.isoformat(),
            "occupancy": _build_occupancy(dict(req.occupancy)),
            "language": req.language,
            "sellingChannel": req.selling_channel,
            "timeout": req.timeout_seconds,
        }
        return body

    def poll_search(self, handle: SearchRunHandle) -> SearchRunHandle:
        progress_token = handle.provider_tokens.get("progress")
        if not progress_token:
            # Defensive — should never happen if the handle came from
            # `start_search`. Mark expired so callers stop polling.
            return replace(handle, status="expired")

        response = endpoints.get_search_progress(
            self._http, progress_token=progress_token
        )
        return replace(
            handle,
            status=_map_status(response.status),
            progress_percent=(
                int(response.progress) if response.progress is not None else handle.progress_percent
            ),
            total_hotels=response.count_hotels or handle.total_hotels,
            total_offers=response.count_offers or handle.total_offers,
        )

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
        results_token = handle.provider_tokens.get("results")
        if not results_token:
            return SearchPage(
                offers=[], page=page, page_size=page_size, total=0, has_more=False
            )

        query = _filters_to_query(
            filters,
            sort=sort,
            page=page,
            page_size=page_size,
            currency=currency,
        )
        try:
            response = endpoints.get_search_results(
                self._http,
                srk=handle.provider_run_ref,
                results_token=results_token,
                query=query,
            )
        except IrixBadRequestError as exc:
            # IRIX returns 400 "The requested page (X) exceeds the limit of 0
            # pages" when the FILTERED result set is empty. That's a normal
            # "no matches" — not an error — so flatten it to an empty page.
            msg = str(exc)
            if "exceeds the limit of 0 pages" in msg or '"exceeds":' in msg:
                return SearchPage(
                    offers=[],
                    page=page,
                    page_size=page_size,
                    total=0,
                    has_more=False,
                )
            raise

        # IRIX results listing returns hotels WITHOUT a per-hotel ``offers[]``
        # array — they carry ``minPrice``/``boardBasis``/``nonRefundable``
        # summaries instead. ``normalize_list_hotel`` handles that shape.
        offers: list[NormalizedOffer] = []
        for hotel in response.hotels:
            offer = normalize_list_hotel(hotel, srk=handle.provider_run_ref)
            if offer is None:
                continue
            offers.append(offer)

        # Pagination — prefer the ``pages`` envelope IRIX returns inline.
        # Fall back to the legacy flat fields (older response variants),
        # then to ``len(offers)`` as a last resort.
        pages = response.pages
        if pages is not None:
            total = (
                pages.total_items
                if pages.total_items is not None
                else pages.total
                if pages.total is not None
                else len(offers)
            )
            current_page = pages.current if pages.current is not None else page
            total_pages = pages.total if pages.total is not None else None
            has_more = (
                current_page < total_pages
                if total_pages is not None
                else page * page_size < int(total or 0)
            )
        else:
            total = (
                response.total
                if response.total is not None
                else response.total_items
                if response.total_items is not None
                else len(offers)
            )
            has_more = False
            if response.page_count is not None and response.page is not None:
                has_more = response.page < response.page_count
            elif total is not None:
                has_more = page * page_size < total

        return SearchPage(
            offers=offers,
            page=page,
            page_size=page_size,
            total=int(total or 0),
            has_more=bool(has_more),
        )


def _hotel_id_for_no_avail(hotel: IrixHotelWithOffers) -> str | None:
    """Recover the provider id from a hotel that produced no offers.

    Used only to bucket into ``no_availability`` — we don't want to drop
    these on the floor or the agent will think the request never reached
    the supplier.
    """

    for candidate in (hotel.index, hotel.id, hotel.details.id if hotel.details else None):
        if candidate is not None:
            return str(candidate)
    return None
