"""IRIX hotel responses → :class:`NormalizedOffer`.

This is the boundary between IRIX-shaped pydantic models and the
provider-neutral dataclasses the protocol exports. Three responsibilities:

* Stamp freshness so downstream callers know how old the data is.
* Pack the unsanitized provider envelope into ``provider_meta_raw`` (the
  MCP layer strips it before returning to the LLM — see
  ``mcp_tools/services.py``'s ``_strip_provider_secrets``).
* Apply the same hygiene the ingestion normalize layer uses for strings
  (strip + None for empties) so downstream comparisons stay sane.

The freshness envelope here is intentionally simpler than the ingestion
side's: request-path responses are produced **now** by the supplier, so
``source_timestamp == loaded_at`` and ``expires_at`` is just
``now + TTL`` (defaults to 10 minutes, the same as IRIX's typical search
results validity). When a downstream consumer needs a tighter TTL it can
inspect ``provider_meta_raw["raw"]["tokens"]`` and clamp on the JWT
``exp`` claim.
"""

from __future__ import annotations

import html
from datetime import UTC, datetime, timedelta
from typing import Any

from travel_catalog.apps.mcp_tools.hotels_search_client import NormalizedOffer
from travel_catalog.integrations.irix.models_irix import (
    IrixHotelWithOffers,
    IrixOffer,
    IrixPackage,
)

PROVIDER_NAME = "irix"

# Default freshness window for hotel-search responses. IRIX search results
# expire on the order of 10 minutes server-side (token JWT carries the
# exact deadline); 10 min keeps our local stamp consistent without
# parsing the JWT every time.
DEFAULT_RESULTS_TTL_SECONDS = 600


def _clean_str(value: str | None) -> str | None:
    """HTML-decode + strip; empty → None.

    IRIX hotel names occasionally arrive HTML-encoded
    (``&#039;ROYAL&#039;``) — match the ingestion side's hygiene so
    UI / agent prompts see the same shape across both paths.
    """

    if value is None:
        return None
    decoded = html.unescape(value).strip()
    return decoded or None


def _stamp_freshness(now: datetime | None = None) -> dict[str, str]:
    """Build a freshness envelope for a single supplier response."""

    now = now or datetime.now(UTC)
    return {
        "source": PROVIDER_NAME,
        "source_timestamp": now.isoformat(),
        "loaded_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=DEFAULT_RESULTS_TTL_SECONDS)).isoformat(),
    }


def _hotel_provider_id(hotel: IrixHotelWithOffers) -> str:
    """Return the canonical numeric hotel id as a string.

    IRIX uses ``index`` in async/results responses and ``id`` in some
    sync responses. We prefer ``index`` then fall back to ``id``, then
    to ``details.id``. Empty string falls out as a last-resort sentinel
    — the caller filters those.
    """

    candidate = hotel.index
    if candidate is None:
        candidate = hotel.id
    if candidate is None and hotel.details is not None:
        candidate = hotel.details.id
    return str(candidate) if candidate is not None else ""


def _board_basis_codes(hotel: IrixHotelWithOffers) -> list[str]:
    if not hotel.board_basis:
        return []
    return [tag.code for tag in hotel.board_basis if tag.code]


def _refundable(hotel: IrixHotelWithOffers) -> bool:
    """True when at least one ``nonRefundable`` row is the refundable code.

    Spec: each ``NonRefundableType`` has a ``code`` that is one of
    ``"refundable"`` / ``"nonrefundable"``. ``True`` here means *some*
    bookable rate is refundable — the rest of the funnel can re-derive
    a per-offer flag from ``provider_meta_raw`` if needed.
    """

    if not hotel.non_refundable:
        # When IRIX omits the breakdown, default to True — we have no
        # signal saying the hotel is non-refundable.
        return True
    return any(
        item.code == "refundable" for item in hotel.non_refundable if item.code
    )


def _first_offer(hotel: IrixHotelWithOffers) -> IrixOffer | None:
    return hotel.offers[0] if hotel.offers else None


def _first_package(offer: IrixOffer | None) -> IrixPackage | None:
    if offer is None or not offer.packages:
        return None
    return offer.packages[0]


def _min_price_and_currency(
    hotel: IrixHotelWithOffers, offer: IrixOffer | None
) -> tuple[float, str]:
    """Pick the most specific price + currency available.

    Priority: hotel.minPrice → offer.minPrice → first package selling
    price → fallback (0.0, ""). The MCP layer treats a 0.0 price as
    "indicative only".
    """

    if hotel.min_price and hotel.min_price.value is not None:
        return (
            float(hotel.min_price.value),
            (hotel.min_price.currency or "") or "",
        )
    if offer is not None and offer.min_price and offer.min_price.value is not None:
        return (
            float(offer.min_price.value),
            (offer.min_price.currency or "") or "",
        )
    pkg = _first_package(offer)
    if pkg and pkg.price and pkg.price.selling and pkg.price.selling.value is not None:
        return (
            float(pkg.price.selling.value),
            (pkg.price.selling.currency or "") or "",
        )
    return (0.0, "")


def _room_mix(offer: IrixOffer | None) -> list[dict[str, Any]]:
    """Derive a per-room ``room_mix`` from the first package's rooms.

    The protocol shape is intentionally loose (``list[dict]``) so we can
    enrich it later without a contract change. Today's keys:

    * ``code`` — room reference / room code (per package room).
    * ``type`` — board basis if the priced-room carries one; else None.
    * ``adults`` / ``children`` — occupancy as ints (defaults 0).
    * ``price`` — per-room selling price if present (else None).
    """

    pkg = _first_package(offer)
    if pkg is None:
        return []

    # Build an index of priced-room details (by room index) so we can
    # enrich the package rooms with board + price.
    priced_by_index: dict[int, dict[str, Any]] = {}
    if offer is not None:
        for room in offer.rooms:
            if room.index is None:
                continue
            priced_by_index[int(room.index)] = {
                "type": room.board_basis or room.board,
                "price": (
                    float(room.price.selling.value)
                    if room.price and room.price.selling and room.price.selling.value is not None
                    else None
                ),
            }

    out: list[dict[str, Any]] = []
    for pkg_room in pkg.package_rooms:
        occ = pkg_room.occupancy
        adults = (occ.adults if occ and occ.adults is not None else 0) or 0
        children = len(occ.children_ages) if occ and occ.children_ages else 0
        # Pull the first room reference for a code/index pointer.
        ref = pkg_room.room_references[0] if pkg_room.room_references else {}
        room_index = ref.get("roomCode") or ref.get("roomIndex") or ref.get("index")
        code = str(room_index) if room_index is not None else None

        details: dict[str, Any] = {}
        try:
            if room_index is not None:
                details = priced_by_index.get(int(room_index), {})
        except (TypeError, ValueError):
            details = {}

        out.append(
            {
                "code": code,
                "type": details.get("type"),
                "adults": int(adults),
                "children": int(children),
                "price": details.get("price"),
            }
        )
    return out


def _rate_tags(hotel: IrixHotelWithOffers, offer: IrixOffer | None) -> list[str]:
    tags: list[str] = []
    if hotel.rate_tags:
        tags.extend(t for t in hotel.rate_tags if t)
    if offer is not None and offer.rate_tags:
        tags.extend(t for t in offer.rate_tags if t)
    # De-dupe while preserving order.
    seen: set[str] = set()
    out: list[str] = []
    for tag in tags:
        if tag not in seen:
            seen.add(tag)
            out.append(tag)
    return out


def normalize_offer(
    hotel: IrixHotelWithOffers,
    *,
    srk: str,
    now: datetime | None = None,
) -> NormalizedOffer | None:
    """IRIX hotel-with-offers row → :class:`NormalizedOffer`.

    Returns ``None`` when the hotel has no offers (caller buckets those
    into ``ShortlistResponse.no_availability``). Empty-offers responses
    arrive from IRIX whenever the supplier has matching inventory but
    nothing passes the rate filters — the catalog still reports them
    so the agent can suggest broadening the search.
    """

    offer = _first_offer(hotel)
    if offer is None:
        return None

    provider_id = _hotel_provider_id(hotel)
    if not provider_id:
        return None

    price_value, currency = _min_price_and_currency(hotel, offer)
    pkg = _first_package(offer)
    package_token = pkg.package_token if pkg else None

    # Address / geo: prefer the rich `details` block, fall back to the
    # hotel header (sync responses include header-level address only).
    details = hotel.details
    address = _clean_str(details.address if details else hotel.address)
    if details and details.geolocation:
        lat = details.geolocation.latitude
        lon = details.geolocation.longitude
    elif hotel.geolocation:
        lat = hotel.geolocation.latitude
        lon = hotel.geolocation.longitude
    else:
        lat = lon = None

    name = (
        _clean_str(details.name) if details and details.name else _clean_str(hotel.name)
    ) or f"hotel-{provider_id}"
    stars = (details.stars if details and details.stars is not None else hotel.stars)

    provider_meta_raw: dict[str, Any] = {
        "provider": PROVIDER_NAME,
        "srk": srk,
        "supplier": (
            {
                "code": offer.system.code if offer.system else None,
                "alias": offer.system.alias if offer.system else None,
            }
            if offer.system
            else None
        ),
        "freshness": _stamp_freshness(now),
        "raw": {
            "hotel_index": hotel.index,
            "hotel_id": hotel.id,
            "offer_id": offer.id,
            "package_code": pkg.package_code if pkg else None,
            "recommended": hotel.recommended,
            "special_deal": hotel.special_deal,
            "non_refundable": [
                {
                    "code": item.code,
                    "price": {
                        "value": item.price.value if item.price else None,
                        "currency": item.price.currency if item.price else None,
                    },
                }
                for item in (hotel.non_refundable or [])
            ],
        },
    }

    return NormalizedOffer(
        hotel_provider_id=provider_id,
        hotel_natural_key=f"irix:hotel:{provider_id}",
        name=name,
        stars=stars,
        address=address,
        latitude=lat,
        longitude=lon,
        min_price_value=price_value,
        currency=currency,
        board_basis=_board_basis_codes(hotel),
        refundable=_refundable(hotel),
        room_mix=_room_mix(offer),
        package_token=package_token,
        rate_tags=_rate_tags(hotel, offer),
        provider_meta_raw=provider_meta_raw,
    )


def normalize_list_hotel(
    hotel: IrixHotelWithOffers,
    *,
    srk: str,
    now: datetime | None = None,
) -> NormalizedOffer | None:
    """Normalize a hotel from ``GET /search/results/{srk}`` (list endpoint).

    The list endpoint returns hotels WITHOUT a per-hotel ``offers[]`` array
    — instead each hotel carries ``minPrice``, ``boardBasis``, and
    ``nonRefundable`` summaries. That's enough to build a
    :class:`NormalizedOffer` row (without a ``package_token`` — the agent
    must call ``shortlist_with_prices`` or refine into a sync search to
    actually book).
    """

    provider_id = _hotel_provider_id(hotel)
    if not provider_id:
        return None
    if not hotel.min_price or hotel.min_price.value is None:
        # No price → nothing useful to show. Skip.
        return None

    price_value = float(hotel.min_price.value)
    currency = (hotel.min_price.currency or "") or ""

    details = hotel.details
    address = _clean_str(details.address if details else hotel.address)
    if details and details.geolocation:
        lat = details.geolocation.latitude
        lon = details.geolocation.longitude
    elif hotel.geolocation:
        lat = hotel.geolocation.latitude
        lon = hotel.geolocation.longitude
    else:
        lat = lon = None

    name = (
        _clean_str(details.name) if details and details.name else _clean_str(hotel.name)
    ) or f"hotel-{provider_id}"
    stars = (details.stars if details and details.stars is not None else hotel.stars)

    provider_meta_raw: dict[str, Any] = {
        "provider": PROVIDER_NAME,
        "srk": srk,
        "supplier": None,
        "freshness": _stamp_freshness(now),
        "raw": {
            "hotel_index": hotel.index,
            "hotel_id": hotel.id,
            "recommended": hotel.recommended,
            "special_deal": hotel.special_deal,
            "non_refundable": [
                {
                    "code": item.code,
                    "price": {
                        "value": item.price.value if item.price else None,
                        "currency": item.price.currency if item.price else None,
                    },
                }
                for item in (hotel.non_refundable or [])
            ],
            "list_endpoint": True,
        },
    }

    return NormalizedOffer(
        hotel_provider_id=provider_id,
        hotel_natural_key=f"irix:hotel:{provider_id}",
        name=name,
        stars=stars,
        address=address,
        latitude=lat,
        longitude=lon,
        min_price_value=price_value,
        currency=currency,
        board_basis=_board_basis_codes(hotel),
        refundable=_refundable(hotel),
        room_mix=[],
        # No per-package token on the list endpoint — the caller has to
        # follow up with shortlist_with_prices to get a bookable token.
        package_token=None,
        rate_tags=_rate_tags(hotel, None),
        provider_meta_raw=provider_meta_raw,
    )
