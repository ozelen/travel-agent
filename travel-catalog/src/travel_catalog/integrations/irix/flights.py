"""IRIX Flights search — synchronous POST + normalize.

Sibling to ``client.py`` (hotels). Shares the same OAuth client
(``IrixClient``) but the flights endpoint is fully synchronous: one
``POST /flights/v1/search`` returns ``{srk, tokens, dataLists, offers}``
directly — no async start / poll / token-handshake dance.

What this module owns:

* HTTP call against ``/flights/v1/search`` with the IRIX request shape
  (``originDestinations``, ``passengers``, ``sellingChannel``, …).
* Mapping IRIX ``FlightOfferType`` → a flat ``NormalizedFlight`` row the
  agent's ``rank_and_propose`` understands without any further reshape.
* Aggregating segments per direction so we can surface ``stops`` and
  ``duration_hours`` as single numbers the LLM can compare.

What this module does NOT own:

* OAuth token lifecycle — that's ``IrixClient``.
* Destination text → IATA code resolution — that's the MCP-tool service
  in ``apps/mcp_tools/services.py``. We accept IATA codes here.
* Pre-book / book — out of scope until a dedicated write-scope tool
  lands (parallel to hotels' future booking path).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date as date_type
from typing import Any

from django.conf import settings

from travel_catalog.integrations.irix.client import (
    IrixBadRequestError,
    IrixHotelsClient as IrixClient,
)

log = logging.getLogger(__name__)


# --- normalized output shape -------------------------------------------------


@dataclass(slots=True)
class NormalizedFlight:
    """Flat shape consumed by ``agent_api.graph.demo_nodes._rank_flights`` and
    ``_summarize_flights``. Keys mirror what the stub used to produce so the
    rest of the pipeline doesn't care which provider answered."""

    flight_id: str
    carrier: str
    carrier_name: str
    origin: str
    destination: str
    stops: int
    duration_hours: int
    outbound_date: str
    return_date: str | None
    cabin: str
    refundable: bool
    price_per_pax_usd: float
    price_total_usd: float

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "flight_id": self.flight_id,
            "carrier": self.carrier,
            "carrier_name": self.carrier_name,
            "origin": self.origin,
            "destination": self.destination,
            "stops": self.stops,
            "duration_hours": self.duration_hours,
            "outbound_date": self.outbound_date,
            "return_date": self.return_date,
            "cabin": self.cabin,
            "refundable": self.refundable,
            "price_per_pax_usd": self.price_per_pax_usd,
            "price_total_usd": self.price_total_usd,
        }


# --- request builder --------------------------------------------------------


def _passenger_block(adults: int, children: int) -> dict[str, Any]:
    """Build the IRIX ``passengers.ptcList``.

    IRIX's PTC (passenger type code) split:
      * ADT — 18+
      * CHD — 2..17
      * INF — 0..1 (we don't surface infants in the demo)
    """

    ptc: list[dict[str, Any]] = []
    if adults > 0:
        ptc.append({"ptc": "ADT", "count": int(adults)})
    if children > 0:
        ptc.append({"ptc": "CHD", "count": int(children)})
    return {"ptcList": ptc}


def build_search_body(
    *,
    origin_iata: str,
    destination_iata: str,
    depart_date: date_type | str,
    return_date: date_type | str | None,
    adults: int,
    children: int,
    nationality_id: int,
    cabin: str = "economy",
    language: str = "en_GB",
    selling_channel: str = "B2B",
    timeout_seconds: int = 15,
) -> dict[str, Any]:
    """Render the IRIX ``SyncSearchInput`` body."""

    if not origin_iata or not destination_iata:
        raise ValueError("origin and destination IATA codes are required")

    origin_destinations: list[dict[str, Any]] = [
        {
            "origin": {"code": origin_iata.upper()},
            "destination": {"code": destination_iata.upper()},
            "date": str(depart_date),
        }
    ]
    if return_date:
        origin_destinations.append(
            {
                "origin": {"code": destination_iata.upper()},
                "destination": {"code": origin_iata.upper()},
                "date": str(return_date),
            }
        )

    body: dict[str, Any] = {
        "originDestinations": origin_destinations,
        "passengers": {
            "leaderNationality": int(nationality_id),
            **_passenger_block(adults, children),
        },
        "sellingChannel": selling_channel,
        "language": language,
        "timeout": int(timeout_seconds),
        "options": {
            # Use the IRIX-defined cabin code; spec accepts the lowercase
            # words for these enums.
            "cabin": cabin,
        },
    }
    return body


# --- response normalizer ----------------------------------------------------


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _coerce_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_hhmm_to_minutes(s: str) -> int:
    """IRIX flight durations are ``HH:MM`` strings (e.g. ``"30:50"``)."""

    if not isinstance(s, str) or ":" not in s:
        return 0
    try:
        h, m = s.split(":", 1)
        return int(h) * 60 + int(m)
    except (TypeError, ValueError):
        return 0


def _build_flight_index(data_lists: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index ``dataLists.flightList`` by ``key`` for O(1) lookup."""

    return {f["key"]: f for f in (data_lists.get("flightList") or []) if isinstance(f, dict) and "key" in f}


def _build_segment_index(data_lists: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["key"]: s for s in (data_lists.get("flightSegmentList") or []) if isinstance(s, dict) and "key" in s}


def _resolve_offer_flights(
    offer: dict[str, Any], flight_idx: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Per-direction flight entries (one per ``flightsOverview`` direction)."""

    out: list[dict[str, Any]] = []
    for direction in offer.get("flightsOverview") or []:
        for ref in direction.get("flightReferences") or []:
            fl = flight_idx.get(ref)
            if fl:
                out.append(fl)
                break  # one flight per direction is what we surface
    return out


def _max_direction_stops(direction_flights: list[dict[str, Any]]) -> int:
    """Worst direction's stop count — what a traveller actually experiences."""

    worst = 0
    for fl in direction_flights:
        segs = len(fl.get("segmentReferences") or [])
        worst = max(worst, max(0, segs - 1))
    return worst


def _total_duration_minutes(direction_flights: list[dict[str, Any]]) -> int:
    """Sum of each direction's ``flightDetails.duration`` (HH:MM)."""

    total = 0
    for fl in direction_flights:
        details = fl.get("flightDetails") or {}
        total += _parse_hhmm_to_minutes(details.get("duration", ""))
    return total


def _first_carrier(
    direction_flights: list[dict[str, Any]], segment_idx: dict[str, dict[str, Any]]
) -> tuple[str, str]:
    """First marketing carrier (IATA + name) across all directions."""

    for fl in direction_flights:
        for seg_ref in fl.get("segmentReferences") or []:
            seg = segment_idx.get(seg_ref)
            if not seg:
                continue
            mc = seg.get("marketingCarrier") or seg.get("operatingCarrier") or {}
            airline = (mc or {}).get("airline") or {}
            code = airline.get("code")
            name = airline.get("name")
            if code:
                return code, name or code
    return "", ""


def _is_refundable(fare_details: dict[str, Any] | None) -> bool:
    """Best-effort refundability flag. IRIX's exact shape varies by provider."""

    if not isinstance(fare_details, dict):
        return False
    tags = fare_details.get("rateTags") or []
    if isinstance(tags, list) and any(
        (isinstance(t, str) and "refund" in t.lower()) for t in tags
    ):
        return True
    cancel = fare_details.get("cancellation") or {}
    if isinstance(cancel, dict) and cancel.get("refundable") is True:
        return True
    return False


# Rough IQD → USD reference rate. The IRIX supplier we're hitting quotes
# in Iraqi Dinar (this is a quirk of the connected supplier, not IRIX-
# wide). For the demo we convert at the boundary so the rank / summary
# functions can keep operating in USD. Production: pull a daily FX rate
# from a reliable source, or push currency normalization into a dedicated
# layer with audit trail.
_IQD_PER_USD = 1310.0
_FX: dict[str, float] = {"USD": 1.0, "IQD": 1.0 / _IQD_PER_USD}


def _to_usd(value: float, currency: str) -> float:
    if not value:
        return 0.0
    rate = _FX.get((currency or "").upper())
    if rate is None:
        # Unknown currency — surface as-is rather than guess. Caller can
        # decide whether to drop the offer or label it differently.
        return value
    return value * rate


def _offer_price(offer: dict[str, Any]) -> tuple[float, str, float]:
    """Return (raw_total, currency, total_usd) from an IRIX offer.

    ``offerItems[0].price.fullFare`` is the per-itinerary all-in total
    (already multiplied by passenger count). Currency is whatever the
    supplier quoted; we convert to USD for the agent's ranker.
    """

    items = offer.get("offerItems") or []
    if items and isinstance(items, list):
        first = items[0] or {}
        price = first.get("price") or {}
        if isinstance(price, dict):
            raw = _coerce_float(price.get("fullFare"))
            cur = price.get("currency") or "USD"
            return raw, cur, _to_usd(raw, cur)
    return 0.0, "USD", 0.0


def normalize_offer(
    offer: dict[str, Any],
    *,
    flight_idx: dict[str, dict[str, Any]],
    segment_idx: dict[str, dict[str, Any]],
    origin_iata: str,
    destination_iata: str,
    depart_date: str,
    return_date: str | None,
    adults: int,
    children: int,
    cabin: str,
) -> NormalizedFlight | None:
    """Turn one ``FlightOfferType`` into a ``NormalizedFlight`` row.

    IRIX returns reference-graph shapes: offer → flightReferences →
    dataLists.flightList → segmentReferences → dataLists.flightSegmentList.
    We resolve refs into the actual data and flatten."""

    direction_flights = _resolve_offer_flights(offer, flight_idx)
    if not direction_flights:
        return None
    stops = _max_direction_stops(direction_flights)
    duration_min = _total_duration_minutes(direction_flights)
    duration_hours = max(1, round(duration_min / 60)) if duration_min else 0
    carrier_code, carrier_name = _first_carrier(direction_flights, segment_idx)
    fare_details = offer.get("fareDetails")
    _raw_total, _currency, price_total_usd = _offer_price(offer)
    pax = max(1, adults + children)
    price_per_pax = round(price_total_usd / pax, 2) if price_total_usd else 0.0
    return NormalizedFlight(
        flight_id=str(offer.get("index") or f"{origin_iata}{destination_iata}_{stops}stops"),
        carrier=carrier_code or "??",
        carrier_name=carrier_name or carrier_code or "Unknown",
        origin=origin_iata.upper(),
        destination=destination_iata.upper(),
        stops=stops,
        duration_hours=duration_hours,
        outbound_date=depart_date,
        return_date=return_date,
        cabin=cabin,
        refundable=_is_refundable(fare_details if isinstance(fare_details, dict) else None),
        price_per_pax_usd=round(price_per_pax, 2),
        price_total_usd=round(price_total_usd, 2),
    )


# --- top-level search -------------------------------------------------------


def _client_from_settings() -> IrixClient:
    """One client per process, lazily built so test-time imports stay cheap."""

    return IrixClient(
        base_url=settings.IRIX_HOTELS_BASE_URL,
        token_url=settings.IRIX_HOTELS_TOKEN_URL,
        client_id=settings.IRIX_HOTELS_CLIENT_ID,
        client_secret=settings.IRIX_HOTELS_CLIENT_SECRET,
        # Hotels scope is what we currently provision; flights needs its own.
        scopes=getattr(
            settings,
            "IRIX_FLIGHTS_SCOPES",
            "read:flights-search",
        ),
    )


_CLIENT: IrixClient | None = None


def get_client() -> IrixClient:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = _client_from_settings()
    return _CLIENT


def search_flights(
    *,
    origin_iata: str,
    destination_iata: str,
    depart_date: date_type | str,
    return_date: date_type | str | None,
    adults: int,
    children: int,
    nationality_id: int,
    cabin: str = "economy",
    language: str = "en_GB",
    timeout_seconds: int = 15,
    max_results: int = 10,
) -> list[NormalizedFlight]:
    """Single-shot live IRIX flights search.

    Returns normalized rows in IRIX's order; ranking + summarization is the
    caller's job. Raises ``IrixBadRequestError`` for 4xx / IRIX validation
    errors so the MCP-layer wrapper can convert them into structured tool
    errors instead of breaking the agent's message history.
    """

    body = build_search_body(
        origin_iata=origin_iata,
        destination_iata=destination_iata,
        depart_date=depart_date,
        return_date=return_date,
        adults=adults,
        children=children,
        nationality_id=nationality_id,
        cabin=cabin,
        language=language,
        timeout_seconds=timeout_seconds,
    )
    client = get_client()
    log.info(
        "[irix.flights] search %s→%s %s..%s adults=%d children=%d",
        origin_iata,
        destination_iata,
        depart_date,
        return_date or "(oneway)",
        adults,
        children,
    )
    try:
        resp = client.post_json("/flights/v1/search", json=body)
    except IrixBadRequestError as exc:
        # Make IRIX's complaint visible to the agent rather than a 500.
        log.warning("[irix.flights] 4xx from IRIX: %s", exc)
        raise

    offers = (resp or {}).get("offers") or []
    data_lists = (resp or {}).get("dataLists") or {}
    flight_idx = _build_flight_index(data_lists)
    segment_idx = _build_segment_index(data_lists)
    depart_str = str(depart_date)
    return_str = str(return_date) if return_date else None
    out: list[NormalizedFlight] = []
    for raw in offers[:max_results]:
        if not isinstance(raw, dict):
            continue
        n = normalize_offer(
            raw,
            flight_idx=flight_idx,
            segment_idx=segment_idx,
            origin_iata=origin_iata,
            destination_iata=destination_iata,
            depart_date=depart_str,
            return_date=return_str,
            adults=adults,
            children=children,
            cabin=cabin,
        )
        if n is not None:
            out.append(n)
    log.info("[irix.flights] %d offers normalized (of %d raw)", len(out), len(offers))
    return out
