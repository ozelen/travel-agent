"""Reduced-scope demo nodes — the agent flow the user asked for:

    1. gather trip details (extract + clarify in a loop across turns)
    2. find flights AND hotels for that intent
    3. filter & display top picks
    4. emulate booking and produce an itinerary

The full TA-015 prompt set and TA-016 memory model are deferred. These
nodes use an in-process ``intent_store`` and call OpenAI/Anthropic via
the existing :mod:`agent_api.llm` interfaces.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from agent_api.graph.state import ConversationState
from agent_api.llm.interface import ChatMessage, LLMClient
from agent_api.mcp.interface import AuthPrincipal, CatalogMcpClient
from agent_api.mcp.types import (
    CityDestination,
    CityRef,
    OccupancyInput,
    RefineFilters,
    RefineSearchInput,
    Room,
    SearchDestinationLiveInput,
)
from agent_api.memory import intent_store, user_store

_log = logging.getLogger(__name__)


# --- intent + extract -----------------------------------------------------

_REQUIRED_INTENT_FIELDS = (
    "origin",
    "destination",
    "check_in",
    "check_out",
    "travellers",
    "budget_usd",
)

_INTENT_SYSTEM = """You are a travel-agent assistant. The user is planning a trip.
You maintain a structured trip intent.

CRITICAL: the intent you output must be the FULL merged object — every field
from the existing draft PLUS any new fields the user just supplied. Never
drop a previously-captured field unless the user explicitly contradicted it.

LANGUAGE HANDLING (very important):

- Detect the BCP-47 language tag of the user's latest message (e.g. "en",
  "uk", "es", "fr", "de", "ar", "pl") and store it as
  ``intent.user_language``. If the user switches language mid-conversation,
  update this field to match the LATEST message.
- ``clarification_question`` MUST be written in the user's language
  (``intent.user_language``). Match the script (Cyrillic for Ukrainian,
  etc.) and politeness register.
- All geographic and structured fields inside ``intent`` (origin,
  destination, preferences) MUST be NORMALIZED to ENGLISH city/region
  names. The downstream travel inventory is English-only. Examples:
  "Барселона" → "Barcelona", "Стамбул" → "Istanbul", "Лондон" → "London".
- Preserve the user's original surface form for context inside an
  optional ``intent.user_language_origin`` and
  ``intent.user_language_destination`` field if you want — but the
  canonical ``origin`` / ``destination`` fields are always English.
- Currency: if the user says "500 euros" / "пятьсот долларов" etc.,
  convert to USD using a rough rate (EUR 1 = USD 1.08, GBP 1 = USD 1.27)
  and put the number into ``budget_usd``.

On every user turn:

1. Read the existing draft.
2. Add anything new from the user's message.
3. Output the COMPLETE merged intent (existing + new).
4. If REQUIRED fields are still missing or ambiguous, ASK ONE short
   follow-up question (in the user's language) that gets the most useful
   missing piece. Don't ask about a field the user already gave you.
5. Once all REQUIRED fields are present, set ready_to_search = true and
   set clarification_question to null.
6. If the user asks to MODIFY an existing trip (e.g. "actually let's go
   to Rome instead"), update only the fields they changed and keep
   everything else. Do NOT re-ask questions you already have answers for.

REQUIRED fields:
- origin: ENGLISH city or airport the traveller departs from
- destination: ENGLISH city or region they want to visit
- check_in: ISO date (YYYY-MM-DD), inferred from natural language if possible
- check_out: ISO date (YYYY-MM-DD)
- travellers: { "adults": int >= 1, "children": int >= 0 }
- budget_usd: total trip budget in USD (number; convert from EUR/GBP/etc.)

ALWAYS-PRESENT field:
- user_language: BCP-47 tag of the current user message

OPTIONAL fields (capture if user mentioned them, otherwise omit):
- preferences: list of short tags ("beach", "city break", "family-friendly", ...)
- min_hotel_stars: integer 1..5
- max_layovers: integer 0..3
- airline_preferences: list of IATA codes

Output STRICT JSON of this shape and NOTHING else:
{
  "intent": { ... merged intent object including user_language ... },
  "missing_required": [ "..." ],     // empty list when complete
  "clarification_question": "..."    // null when complete
                                     // ONE short question in the user's language otherwise
  ,
  "ready_to_search": <bool>          // true iff missing_required is empty
}
"""


def _extract_json(text: str) -> dict[str, Any]:
    """LLMs sometimes wrap JSON in prose / code fences. Pull the first
    top-level JSON object out."""

    text = text.strip()
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise ValueError(f"no JSON object in LLM output: {text[:200]!r}")
    return json.loads(m.group(0))


def _append_event(state: ConversationState, event: dict[str, Any]) -> list[dict[str, Any]]:
    existing = list(state.get("sse_events") or [])
    existing.append(event)
    return existing


async def gather_intent_node(state: ConversationState, *, llm: LLMClient) -> dict[str, Any]:
    """Step 1 of the demo flow: extract + clarify.

    Loads any existing intent for the conversation, calls the LLM with the
    fresh user message, merges the response, and routes by ``ready_to_search``.
    On gaps: sets ``clarification_question`` and an assistant message; the
    edge from this node terminates the turn. On complete intent: writes the
    merged draft to state and falls through to the search nodes.
    """

    conversation_id = state.get("conversation_id", "")
    user_text = state.get("user_message_text", "") or ""
    existing = intent_store.get(conversation_id)

    today_iso = datetime.now(UTC).date().isoformat()
    prompt = (
        f"Today's date is {today_iso}. Any travel dates you infer MUST be in "
        f"the future (>= {today_iso}). If the user says a month/day without a "
        f"year, pick the NEXT occurrence on or after today.\n\n"
        f"Current draft intent: {json.dumps(existing) if existing else '{}'}\n\n"
        f'User just said: "{user_text}"'
    )
    messages = [
        ChatMessage(role="system", content=_INTENT_SYSTEM),
        ChatMessage(role="user", content=prompt),
    ]

    sse = _append_event(
        state,
        {
            "type": "assistant.streaming.start",
            "schema_version": "conversation_event.v1",
            "metadata": {"node": "gather_intent"},
        },
    )

    try:
        completion = await llm.complete(messages, purpose="extract_trip_intent", temperature=0.1)
        data = _extract_json(completion.text)
    except Exception as exc:  # noqa: BLE001
        _log.exception("gather_intent failed")
        sse = _append_event(
            {"sse_events": sse},
            {
                "type": "assistant.streaming.end",
                "schema_version": "conversation_event.v1",
                "metadata": {"node": "gather_intent", "error": str(exc)[:200]},
            },
        )
        return {
            "sse_events": sse,
            "assistant_message_text": (
                "Sorry — I had trouble understanding that. "
                "Could you tell me where you'd like to go?"
            ),
            "clarification_question": "Where are you thinking of going?",
            "ready_to_search": False,
        }

    llm_intent = data.get("intent") or {}
    question = data.get("clarification_question")

    # Belt-and-suspenders merge: even if the LLM accidentally dropped a
    # previously-captured field, we recompute the merged intent so the
    # store never regresses.
    intent = {**existing, **llm_intent}
    # Merge nested dicts one level deep (e.g. travellers: {adults: 2}).
    for k, v in llm_intent.items():
        if isinstance(v, dict) and isinstance(existing.get(k), dict):
            intent[k] = {**existing[k], **v}

    # Recompute missing/ready against the actually-merged intent so the
    # LLM cannot say "ready" while a required field is missing, and
    # cannot insist a field is missing if it is in the merged draft.
    missing = [f for f in _REQUIRED_INTENT_FIELDS if not intent.get(f)]
    # Travellers needs adults>=1 — empty dict isn't enough.
    if isinstance(intent.get("travellers"), dict) and not intent["travellers"].get("adults"):
        if "travellers" not in missing:
            missing.append("travellers")
    ready = not missing

    # Persist the merged draft. Even partial drafts carry over so the
    # next user message can build on them.
    intent_store.set_(conversation_id, intent)

    # Attribute the search to the user the moment the intent has the
    # bare minimum (origin + destination). We snapshot on EVERY ready
    # turn so users get a history of their searches, including ones
    # they later refined. The store caps at 50 per user.
    if ready:
        user_id = user_store.user_for_conversation(conversation_id)
        if user_id:
            user_store.add_search(
                user_id,
                {
                    "intent": dict(intent),
                    "conversation_id": conversation_id,
                },
            )

    sse = _append_event(
        {"sse_events": sse},
        {
            "type": "assistant.streaming.end",
            "schema_version": "conversation_event.v1",
            "metadata": {
                "node": "gather_intent",
                "ready_to_search": ready,
                "missing_required": missing,
                "captured_fields": [k for k in _REQUIRED_INTENT_FIELDS if k in intent],
            },
        },
    )
    # Side-panel feed: every turn that touches the intent emits the
    # current merged snapshot so the widget can render a "trip so far"
    # panel without having to walk the message history itself.
    sse = _append_event(
        {"sse_events": sse},
        {
            "type": "intent.updated",
            "schema_version": "conversation_event.v1",
            "metadata": {
                "intent": intent,
                "missing_required": missing,
                "ready_to_search": ready,
            },
        },
    )

    out: dict[str, Any] = {
        "trip_intent": intent,
        "low_confidence_fields": list(missing),
        "sse_events": sse,
        "ready_to_search": ready,
    }
    if not ready and question:
        # End-of-turn: emit the question as the assistant message.
        sse_q = _append_event(
            out,
            {
                "type": "assistant.message",
                "schema_version": "conversation_event.v1",
                "metadata": {"text": question, "node": "gather_intent"},
            },
        )
        out["sse_events"] = sse_q
        out["assistant_message_text"] = question
        out["clarification_question"] = question
    return out


# --- search: flights stub + hotels MCP ----------------------------------


def _stub_flights(intent: dict[str, Any]) -> list[dict[str, Any]]:
    """Deterministic flight samples shaped by the trip intent.

    Real IRIX flights integration is a separate work item. The stub
    returns 3 plausible options so step 2/3/4 of the demo flow can be
    exercised end-to-end without a real flights provider.
    """

    origin = (intent.get("origin") or "JFK").upper()[:3]
    dest = (intent.get("destination") or "IST").upper()[:3]
    check_in = intent.get("check_in") or "2026-07-04"
    check_out = intent.get("check_out") or "2026-07-08"
    pax = (intent.get("travellers") or {}).get("adults", 2)
    budget = float(intent.get("budget_usd") or 2000.0)

    # 3 options: cheap+long, balanced, premium+nonstop. Prices scale
    # with pax and stay within a sensible fraction of budget.
    base = max(180.0, min(650.0, budget * 0.18 / max(1, pax)))
    return [
        {
            "flight_id": f"FL_{origin}{dest}_economy_2stops",
            "carrier": "QR",
            "carrier_name": "Qatar Airways",
            "origin": origin,
            "destination": dest,
            "stops": 2,
            "duration_hours": 22,
            "outbound_date": check_in,
            "return_date": check_out,
            "cabin": "economy",
            "refundable": False,
            "price_per_pax_usd": round(base, 2),
            "price_total_usd": round(base * pax, 2),
        },
        {
            "flight_id": f"FL_{origin}{dest}_economy_1stop",
            "carrier": "TK",
            "carrier_name": "Turkish Airlines",
            "origin": origin,
            "destination": dest,
            "stops": 1,
            "duration_hours": 14,
            "outbound_date": check_in,
            "return_date": check_out,
            "cabin": "economy",
            "refundable": True,
            "price_per_pax_usd": round(base * 1.4, 2),
            "price_total_usd": round(base * 1.4 * pax, 2),
        },
        {
            "flight_id": f"FL_{origin}{dest}_economy_nonstop",
            "carrier": "TK",
            "carrier_name": "Turkish Airlines",
            "origin": origin,
            "destination": dest,
            "stops": 0,
            "duration_hours": 10,
            "outbound_date": check_in,
            "return_date": check_out,
            "cabin": "economy",
            "refundable": True,
            "price_per_pax_usd": round(base * 1.9, 2),
            "price_total_usd": round(base * 1.9 * pax, 2),
        },
    ]


# Fallback for the common origin airports the LLM tends to refer to by
# city name. Only a small US/EU shortlist — destination resolution goes
# through the catalog ``resolve_destination`` tool which queries the
# 50k+ IRIX city table by name (and returns the IATA from the same row).
# This table is just so an ALREADY-uppercase 3-letter token like "JFK"
# short-circuits without a round-trip.
_KNOWN_IATA: dict[str, str] = {
    "JFK": "JFK",
    "LGA": "LGA",
    "EWR": "EWR",
    "LAX": "LAX",
    "SFO": "SFO",
    "ORD": "ORD",
    "MIA": "MIA",
    "ATL": "ATL",
    "BOS": "BOS",
    "DCA": "DCA",
}


def _maybe_explicit_iata(text: str | None) -> str | None:
    """Accept ``"JFK"``/``"AYT"``-style tokens verbatim. Else None."""

    if not text:
        return None
    raw = text.strip().upper()
    if len(raw) == 3 and raw.isalpha():
        return raw
    if raw in _KNOWN_IATA:
        return _KNOWN_IATA[raw]
    return None


async def _resolve_destination(text: str | None) -> dict[str, Any] | None:
    """Look ``text`` up via ``catalog.resolve_destination``.

    Returns ``{"natural_key": "irix:city:626", "iata": "BCN",
    "name": "BARCELONA"}`` for the top match, or ``None`` when the
    catalog can't resolve the name. Used by both the flights and the
    stays nodes — one lookup gives us BOTH the city natural_key needed
    by ``search_destination_live`` AND the IATA code needed by
    ``find_flights_live``, so we never fall back to silent defaults
    (which historically routed every unknown destination to Istanbul).
    """

    import os
    import httpx

    if not text:
        return None
    base = os.environ.get("CATALOG_MCP_URL", "http://travel-catalog:8001/mcp").rstrip("/")
    url = f"{base}/tools/resolve_destination"
    envelope = {
        "args": {"query": text.strip(), "limit": 1},
        "auth": {
            "principal_kind": "service",
            "principal_id": "agent-api",
            "scopes": ["catalog.read"],
        },
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            resp = await http.post(url, json=envelope)
        if resp.status_code >= 400:
            _log.warning(
                "resolve_destination %r → HTTP %d", text, resp.status_code
            )
            return None
        data = resp.json()
        if data.get("status") != "succeeded":
            return None
        cands = (data.get("result") or {}).get("candidates") or []
        if not cands:
            return None
        top = cands[0]
        return {
            "natural_key": top.get("natural_key"),
            "iata": top.get("iata"),
            "name": top.get("name"),
        }
    except Exception as exc:  # noqa: BLE001
        _log.warning("resolve_destination %r failed: %s", text, exc)
        return None


async def find_flights_node(state: ConversationState) -> dict[str, Any]:
    """Step 2a: emit flight options from the real IRIX search.

    Resolves origin + destination via the catalog's
    ``resolve_destination`` tool (free-text → IATA), then calls the real
    ``catalog.find_flights_live`` MCP tool. **No silent fallback to
    synthetic flights** — if IRIX has no inventory for the route/dates
    the agent reports zero results so the user can adjust the trip,
    instead of seeing convincing-but-fake "Qatar Airways VAL→BAR".
    """

    intent = state.get("trip_intent") or {}

    # Step A: resolve origin + destination IATA. Origin is usually a
    # short airport code already (JFK/LAX/etc); destination is usually
    # a city name that needs DB lookup.
    origin = _maybe_explicit_iata(intent.get("origin"))
    if not origin:
        resolved_o = await _resolve_destination(intent.get("origin"))
        origin = (resolved_o or {}).get("iata")
    dest = _maybe_explicit_iata(intent.get("destination"))
    if not dest:
        resolved_d = await _resolve_destination(intent.get("destination"))
        dest = (resolved_d or {}).get("iata")

    travellers = intent.get("travellers") or {}
    adults = int(travellers.get("adults", 2) or 2)
    children = int(travellers.get("children", 0) or 0)
    check_in = intent.get("check_in") or "2026-07-04"
    check_out = intent.get("check_out") or "2026-07-08"

    sse = _append_event(
        state,
        {
            "type": "tool_call.started",
            "schema_version": "conversation_event.v1",
            "metadata": {"tool_name": "catalog.find_flights_live"},
        },
    )

    flights: list[dict[str, Any]] = []
    warning: str | None = None

    if not origin or not dest:
        warning = (
            "Could not resolve airport codes for "
            f"origin={intent.get('origin')!r}, destination={intent.get('destination')!r}. "
            "Try giving an IATA code (e.g. JFK, LAX, BCN)."
        )
    else:
        try:
            data = await _call_mcp_find_flights(
                origin=origin,
                destination=dest,
                depart=check_in,
                return_=check_out,
                adults=adults,
                children=children,
                nationality_iso="US",  # demo default; intent doesn't track this
            )
            if data and isinstance(data.get("flights"), list) and data["flights"]:
                flights = list(data["flights"])
            else:
                warning = (
                    f"IRIX has no flight inventory for {origin}→{dest} on "
                    f"{check_in}–{check_out}. Try a different date range."
                )
        except Exception as exc:  # noqa: BLE001
            warning = f"flights MCP failed: {type(exc).__name__}: {str(exc)[:160]}"
            _log.warning("find_flights_node: %s", warning)

    sse = _append_event(
        {"sse_events": sse},
        {
            "type": "tool_call.completed",
            "schema_version": "conversation_event.v1",
            "metadata": {
                "tool_name": "catalog.find_flights_live",
                "result_count": len(flights),
                "source": "irix" if flights else "none",
                "warning": warning,
                "route": f"{origin or '?'}→{dest or '?'}",
            },
        },
    )
    return {"flight_options": flights, "sse_events": sse}


async def _call_mcp_find_flights(
    *,
    origin: str,
    destination: str,
    depart: str,
    return_: str | None,
    adults: int,
    children: int,
    nationality_iso: str,
) -> dict[str, Any]:
    """Bare HTTP POST to the catalog dispatcher's ``find_flights_live`` tool.

    We bypass ``HttpCatalogMcpClient`` because that client's typed methods
    were generated for the hotel tool surface only — for the demo we just
    need a JSON in / JSON out roundtrip against the same dispatcher.
    """

    import os

    import httpx

    base = os.environ.get("CATALOG_MCP_URL", "http://travel-catalog:8001/mcp").rstrip("/")
    url = f"{base}/tools/find_flights_live"
    envelope = {
        "args": {
            "origin_iata": origin,
            "destination_iata": destination,
            "depart_date": depart,
            "return_date": return_,
            "adults": adults,
            "children": children,
            "leader_nationality_iso": nationality_iso,
            "cabin": "economy",
            "max_results": 10,
        },
        "auth": {
            "principal_kind": "service",
            "principal_id": "agent-api",
            "scopes": ["catalog.read"],
        },
    }
    async with httpx.AsyncClient(timeout=30.0) as http:
        resp = await http.post(url, json=envelope)
    resp.raise_for_status()
    data = resp.json()
    status = data.get("status")
    if status in {"failed", "denied"}:
        err = data.get("error") or {}
        raise RuntimeError(f"{err.get('code', status)}: {err.get('message', '')}")
    result = data.get("result") or {}
    return result if isinstance(result, dict) else {}


async def _resolve_destination_city_async(
    intent: dict[str, Any],
) -> tuple[CityDestination | None, str | None]:
    """Look up ``intent.destination`` via the catalog tool.

    Returns ``(CityDestination, resolved_name)`` on success, or
    ``(None, None)`` when the catalog can't resolve the text. Critically
    we do NOT default to Istanbul anymore — an unresolved destination
    surfaces as a clear warning instead of silently returning a totally
    different city's hotels.
    """

    text = (intent.get("destination") or "").strip()
    if not text:
        return (None, None)
    resolved = await _resolve_destination(text)
    if not resolved or not resolved.get("natural_key"):
        return (None, None)
    return (
        CityDestination(city=CityRef(natural_key=resolved["natural_key"])),
        resolved.get("name"),
    )


async def find_stays_node(
    state: ConversationState,
    *,
    mcp: CatalogMcpClient,
    auth: AuthPrincipal,
) -> dict[str, Any]:
    """Step 2b: live IRIX hotel search via
    ``catalog.search_destination_live`` → ``catalog.refine_search``.

    Destination is resolved via the catalog's free-text ``resolve_destination``
    tool — no hardcoded city tables, no silent default to Istanbul. If
    IRIX returns zero inventory we surface that explicitly instead of
    fabricating "indicative" hotels for the wrong city.
    """

    intent = state.get("trip_intent") or {}
    min_class = int(intent.get("min_hotel_stars") or 4)

    conv = state.get("conversation_id", "")
    turn = state.get("turn_id", "")

    rooms_in = intent.get("travellers") or {"adults": 2, "children": 0}
    room = Room(
        adults=int(rooms_in.get("adults", 2) or 2),
        children_ages=[10 for _ in range(int(rooms_in.get("children", 0) or 0))],
    )
    occupancy = OccupancyInput(leader_nationality_iso="GB", rooms=[room])

    # Resolve the destination first. If it's unresolvable we don't even
    # start the search — better to return an explicit "couldn't find that
    # destination" than to substitute someone else's city.
    sse = _append_event(
        state,
        {
            "type": "tool_call.started",
            "schema_version": "conversation_event.v1",
            "metadata": {"tool_name": "catalog.resolve_destination"},
        },
    )
    destination, resolved_name = await _resolve_destination_city_async(intent)
    sse = _append_event(
        {"sse_events": sse},
        {
            "type": "tool_call.completed",
            "schema_version": "conversation_event.v1",
            "metadata": {
                "tool_name": "catalog.resolve_destination",
                "result_count": 1 if destination else 0,
                "resolved_to": resolved_name,
                "warning": (
                    None
                    if destination
                    else f"Could not resolve destination {intent.get('destination')!r}"
                ),
            },
        },
    )
    if not destination:
        return {"hotel_offers": [], "sse_events": sse}

    sse = _append_event(
        {"sse_events": sse},
        {
            "type": "tool_call.started",
            "schema_version": "conversation_event.v1",
            "metadata": {"tool_name": "catalog.search_destination_live"},
        },
    )

    offers: list[dict[str, Any]] = []
    search_run_id: str | None = None
    search_warning: str | None = None
    try:
        start = await mcp.search_destination_live(
            SearchDestinationLiveInput(
                destination=destination,
                check_in=intent.get("check_in", "2026-07-04"),
                check_out=intent.get("check_out", "2026-07-08"),
                occupancy=occupancy,
                currency="USD",
                wait_for_ready=True,
                timeout_seconds=50,
            ),
            conversation_id=conv,
            turn_id=turn,
            auth=auth,
        )
        search_run_id = start.run.search_run_id
    except Exception as exc:  # noqa: BLE001
        search_warning = f"{type(exc).__name__}: {str(exc)[:160]}"
        _log.warning("search_destination_live failed: %s", exc)

    sse = _append_event(
        {"sse_events": sse},
        {
            "type": "tool_call.completed",
            "schema_version": "conversation_event.v1",
            "metadata": {
                "tool_name": "catalog.search_destination_live",
                "result_count": 1 if search_run_id else 0,
                "warning": search_warning,
            },
        },
    )

    if search_run_id:
        sse = _append_event(
            {"sse_events": sse},
            {
                "type": "tool_call.started",
                "schema_version": "conversation_event.v1",
                "metadata": {"tool_name": "catalog.refine_search"},
            },
        )
        wanted_stars = [s for s in (3, 4, 5) if s >= min_class]
        refine_warning: str | None = None
        try:
            page = await mcp.refine_search(
                RefineSearchInput(
                    search_run_id=search_run_id,
                    filters=RefineFilters(classifications=wanted_stars or None),
                    sort="price",
                    page=1,
                    page_size=20,
                ),
                conversation_id=conv,
                turn_id=turn,
                auth=auth,
            )
            # mode="json" so datetimes are ISO strings (SSE encoder
            # can't serialize raw datetime objects).
            offers = [o.model_dump(mode="json") for o in page.offers]
            if not offers:
                refine_warning = (
                    f"IRIX has no {min_class}★+ hotels in "
                    f"{resolved_name or 'this destination'} for those dates."
                )
        except Exception as exc:  # noqa: BLE001
            refine_warning = f"{type(exc).__name__}: {str(exc)[:160]}"
            _log.warning("refine_search failed: %s", exc)
        sse = _append_event(
            {"sse_events": sse},
            {
                "type": "tool_call.completed",
                "schema_version": "conversation_event.v1",
                "metadata": {
                    "tool_name": "catalog.refine_search",
                    "result_count": len(offers),
                    "warning": refine_warning,
                },
            },
        )

    return {"hotel_offers": offers, "sse_events": sse}


def _nights_between(check_in: str | None, check_out: str | None) -> int:
    try:
        d1 = datetime.fromisoformat(check_in or "")
        d2 = datetime.fromisoformat(check_out or "")
        return max(1, (d2 - d1).days)
    except (TypeError, ValueError):
        return 4


# --- step 3 + 4 : rank, compose itinerary --------------------------------


def _rank_flights(flights: list[dict[str, Any]], intent: dict[str, Any]) -> list[dict[str, Any]]:
    max_layovers = intent.get("max_layovers")
    if max_layovers is not None:
        flights = [f for f in flights if f["stops"] <= int(max_layovers)]
    # Score: cheaper + fewer stops is better. Refundable adds a small bonus.
    def score(f: dict[str, Any]) -> float:
        return f["price_total_usd"] + 80 * f["stops"] - (40 if f.get("refundable") else 0)
    return sorted(flights, key=score)[:3]


def _ranked_hotel_price(o: dict[str, Any], nights: int) -> float:
    if "min_price_total_usd" in o:  # synthesized fallback
        return float(o["min_price_total_usd"])
    hotel = o.get("hotel") or {}
    price = (hotel.get("price") or {}).get("amount")
    if price is not None:
        return float(price)
    return 0.0


def _rank_hotels(
    offers: list[dict[str, Any]], intent: dict[str, Any], nights: int
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for o in offers:
        price = _ranked_hotel_price(o, nights)
        stars = (o.get("hotel") or {}).get("hotel_class") if "hotel" in o else o.get("stars")
        out.append({**o, "_price": price, "_stars": stars or 0})
    return sorted(out, key=lambda o: (o["_price"], -(o["_stars"] or 0)))[:3]


# --- comparative summarizers ---------------------------------------------


def _summarize_flights(flights: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Render each flight row for the widget's options table.

    Computes a short comparative blurb so the user sees the trade-off at
    a glance ("Cheaper but more layover time", "Direct, more expensive").
    Deterministic — no LLM call.
    """

    if not flights:
        return []
    cheapest_price = min(f["price_total_usd"] for f in flights)
    fewest_stops = min(f["stops"] for f in flights)
    shortest_duration = min(f["duration_hours"] for f in flights)

    rows: list[dict[str, Any]] = []
    for f in flights:
        price = float(f["price_total_usd"])
        stops = int(f["stops"])
        hours = int(f["duration_hours"])
        carrier = f.get("carrier_name") or f.get("carrier", "")
        bits: list[str] = []
        # Headline trait first.
        if price == cheapest_price and len(flights) > 1:
            bits.append("Cheapest")
        elif stops == fewest_stops and stops == 0:
            bits.append("Direct")
        elif stops == fewest_stops:
            bits.append("Fewest stops")
        # Trade-offs vs cheapest.
        delta = price - cheapest_price
        if delta > 0:
            pct = round(delta / cheapest_price * 100)
            bits.append(f"${int(delta):,} ({pct}%) more than cheapest")
        # Layover penalty.
        if stops > fewest_stops:
            extra = stops - fewest_stops
            bits.append(f"{extra} more layover{'s' if extra != 1 else ''}")
        # Duration framing.
        if hours == shortest_duration and len(flights) > 1:
            bits.append(f"shortest ({hours}h)")
        elif hours > shortest_duration:
            bits.append(f"{hours - shortest_duration}h longer")
        if f.get("refundable"):
            bits.append("refundable")
        # Always tell the user the airline; useful when prices tie.
        summary = "; ".join(bits) if bits else carrier
        rows.append(
            {
                "id": f["flight_id"],
                "name": f"{carrier} — {stops} stop{'s' if stops != 1 else ''}, {hours}h",
                "price_usd": price,
                "summary": summary,
                # Raw payload kept so the widget can show details on demand.
                "raw": f,
            }
        )
    return rows


def _summarize_hotels(hotels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Render each hotel row for the widget's options table."""

    if not hotels:
        return []
    cheapest_price = min(float(h.get("_price", 0) or 0) for h in hotels)
    best_stars = max(int(h.get("_stars", 0) or 0) for h in hotels)

    rows: list[dict[str, Any]] = []
    for h in hotels:
        price = float(h.get("_price", 0) or 0)
        stars = int(h.get("_stars", 0) or 0)
        name = (h.get("hotel") or {}).get("name") or h.get("name") or "Hotel"
        indicative = h.get("indicative") or (
            isinstance(h.get("hotel"), dict)
            and (h["hotel"].get("price") or {}).get("is_indicative")
        )
        bits: list[str] = []
        if price == cheapest_price and len(hotels) > 1:
            bits.append("Cheapest")
        if stars == best_stars and stars > 0:
            bits.append(f"{stars}★ — highest rated of the shortlist")
        elif stars > 0:
            bits.append(f"{stars}★")
        delta = price - cheapest_price
        if delta > 0:
            pct = round(delta / cheapest_price * 100) if cheapest_price else 0
            bits.append(f"${int(delta):,} ({pct}%) more than cheapest")
        if indicative:
            bits.append("indicative pricing")
        summary = "; ".join(bits) if bits else f"{stars}★" if stars else "—"
        rows.append(
            {
                "id": h.get("hotel_natural_key") or name,
                "name": name,
                "price_usd": price,
                "summary": summary,
                "raw": h,
            }
        )
    return rows


async def rank_and_propose_node(state: ConversationState) -> dict[str, Any]:
    """Step 3: rank both lists and emit a structured shortlist."""

    intent = state.get("trip_intent") or {}
    flights = _rank_flights(list(state.get("flight_options") or []), intent)
    nights = _nights_between(intent.get("check_in"), intent.get("check_out"))
    hotels = _rank_hotels(list(state.get("hotel_offers") or []), intent, nights)

    flight_rows = _summarize_flights(flights)
    hotel_rows = _summarize_hotels(hotels)

    sse = _append_event(
        state,
        {
            "type": "options.proposed",
            "schema_version": "conversation_event.v1",
            "metadata": {
                "flights": flight_rows,
                "hotels": hotel_rows,
                "currency": "USD",
                "nights": nights,
            },
        },
    )
    # Also keep the lightweight count event so older consumers don't break.
    sse = _append_event(
        {"sse_events": sse},
        {
            "type": "shortlist.ready",
            "schema_version": "conversation_event.v1",
            "metadata": {
                "flights_count": len(flights),
                "hotels_count": len(hotels),
            },
        },
    )
    return {
        "ranked_flights": flights,
        "ranked_hotels": hotels,
        "sse_events": sse,
    }


def _format_itinerary_text(
    intent: dict[str, Any], flight: dict[str, Any], hotel: dict[str, Any], nights: int
) -> str:
    """Produce a friendly final assistant message (always English).

    Non-English users get this passed through ``_translate_message`` —
    keeping the deterministic English template means the price math
    can't get scrambled in translation.
    """

    travellers = intent.get("travellers") or {}
    adults = travellers.get("adults", 2)
    children = travellers.get("children", 0)
    pax_str = f"{adults} adult{'s' if adults != 1 else ''}"
    if children:
        pax_str += f" + {children} child{'ren' if children != 1 else ''}"

    hotel_name = (hotel.get("hotel") or {}).get("name") or hotel.get("name", "Selected hotel")
    hotel_price = (
        (hotel.get("hotel") or {}).get("price", {}).get("amount")
        if "hotel" in hotel
        else hotel.get("min_price_total_usd")
    )
    hotel_indicative = hotel.get("indicative") or False
    indicative_note = " (indicative)" if hotel_indicative else ""

    total = round(float(flight["price_total_usd"]) + float(hotel_price or 0), 2)
    budget = float(intent.get("budget_usd") or 0)
    over_under = ""
    if budget:
        delta = budget - total
        if delta >= 0:
            over_under = f"  — **${delta:,.0f} under your ${budget:,.0f} budget**"
        else:
            # Explicit minimum budget the user would need.
            min_needed = int(round(total))
            over_under = (
                f"  — **${-delta:,.0f} over your ${budget:,.0f} budget**. "
                f"This is the cheapest combination I could find on those dates; "
                f"you'd need to raise the budget to **at least ${min_needed:,}** "
                f"to make this trip fit."
            )

    lines = [
        f"Here's a proposed itinerary for {pax_str}:",
        "",
        f"**Flight** — {flight['carrier_name']} ({flight['carrier']})",
        f"  {flight['origin']} → {flight['destination']} on {flight['outbound_date']}",
        f"  Return on {flight['return_date']}, {flight['stops']} stop"
        + ("s" if flight["stops"] != 1 else "")
        + f", ~{flight['duration_hours']}h"
        + (", refundable" if flight.get("refundable") else ""),
        f"  ${flight['price_per_pax_usd']:,.0f} pp / ${flight['price_total_usd']:,.0f} total",
        "",
        f"**Stay** — {hotel_name}",
        f"  {nights} nights"
        + (f", {hotel.get('_stars')}★" if hotel.get("_stars") else "")
        + f", ${hotel_price or 0:,.0f}{indicative_note}",
        "",
        f"**Total: ${total:,.0f}**{over_under}",
        "",
        "Shall I book this? (Reply 'book it' to confirm.)",
    ]
    return "\n".join(lines)


def _is_english_locale(tag: str | None) -> bool:
    """True if the tag is empty / starts with 'en'."""
    if not tag:
        return True
    return tag.split("-")[0].lower() == "en"


# BCP-47 → human language name, so the LLM doesn't confuse "uk" with
# British English. (Yes, gpt-4o-mini does this — observed: a request to
# translate to "uk" came back as English with $ silently swapped to £.)
_LANG_NAMES: dict[str, str] = {
    "en": "English",
    "uk": "Ukrainian",
    "ru": "Russian",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "pt": "Portuguese",
    "pl": "Polish",
    "nl": "Dutch",
    "tr": "Turkish",
    "ar": "Arabic",
    "he": "Hebrew",
    "zh": "Chinese (Simplified)",
    "ja": "Japanese",
    "ko": "Korean",
    "hi": "Hindi",
    "ka": "Georgian",
    "cs": "Czech",
    "sv": "Swedish",
    "no": "Norwegian",
    "fi": "Finnish",
    "da": "Danish",
    "el": "Greek",
    "ro": "Romanian",
    "hu": "Hungarian",
    "bg": "Bulgarian",
    "sr": "Serbian",
}


def _language_name(tag: str | None) -> str:
    """Map a BCP-47 tag like 'uk' / 'uk-UA' / 'pt-BR' to a human name.

    Falls back to the raw tag when we don't have a mapping — the LLM
    still has a chance to do the right thing for less common locales.
    """

    if not tag:
        return "English"
    base = tag.split("-")[0].lower()
    return _LANG_NAMES.get(base, tag)


async def _translate_message(text: str, user_language: str | None, llm: LLMClient) -> str:
    """Translate ``text`` into ``user_language`` via the LLM.

    No-op when ``user_language`` is unset or English. Falls back to the
    original English text on translation failure so the user always
    sees *something* — they can't end up with an empty bubble because
    the translator crashed.
    """

    if _is_english_locale(user_language):
        return text
    target = _language_name(user_language)
    system = (
        f"You are a translator. Translate the user's message into {target}. "
        "Preserve markdown (** bold **, line breaks). Keep proper nouns — "
        "IATA airport codes (JFK, BCN, etc.), airline names, and hotel "
        "names — UNCHANGED. Keep all numbers and the '$' currency symbol "
        "EXACTLY as-is (do not swap $ for any other currency). "
        "Output ONLY the translated text, no preface, no quotes, no notes."
    )
    messages = [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=text),
    ]
    try:
        completion = await llm.complete(
            messages, purpose="translate_itinerary", temperature=0.1
        )
        translated = (completion.text or "").strip()
        return translated or text
    except Exception as exc:  # noqa: BLE001
        _log.warning("translate_message failed (lang=%s): %s", user_language, exc)
        return text


def _no_options_message(intent: dict[str, Any]) -> str:
    """Friendly English message when search returned no flights or no hotels.

    Mentions whether the budget itself was the likely blocker so the user
    knows where to give. Translation happens in ``compose_itinerary_node``.
    """

    dest = intent.get("destination") or "that destination"
    budget = intent.get("budget_usd")
    pieces = [
        f"I couldn't put together a complete trip to {dest} on those dates."
    ]
    if budget:
        pieces.append(
            f"Either the route has no inventory right now, or nothing fits "
            f"a ${int(budget):,} budget — try a longer date window, a "
            f"different destination, or raise the budget."
        )
    else:
        pieces.append(
            "Try a longer date window or a different destination."
        )
    return " ".join(pieces)


async def compose_itinerary_node(
    state: ConversationState,
    *,
    llm: LLMClient,
) -> dict[str, Any]:
    """Step 4: emulate booking — pick top-1 flight + top-1 hotel and
    emit an itinerary event + final assistant message.

    Real booking would call the IRIX prebook + book endpoints under the
    ``write:hotels-book`` / ``write:flights-book`` scopes. The demo
    stops at the emulated confirmation so we have a complete narrative
    arc without taking on the full booking flow.
    """

    intent = state.get("trip_intent") or {}
    user_language = intent.get("user_language")
    flights = list(state.get("ranked_flights") or [])
    hotels = list(state.get("ranked_hotels") or [])

    if not flights or not hotels:
        text_en = _no_options_message(intent)
        text = await _translate_message(text_en, user_language, llm)
        sse = _append_event(
            state,
            {
                "type": "assistant.message",
                "schema_version": "conversation_event.v1",
                "metadata": {"text": text, "node": "compose_itinerary"},
            },
        )
        # NOTE: do NOT clear the intent here — the user may amend
        # (different dates, different destination, higher budget) and we
        # want to keep their answers. ``startFresh`` from the widget is
        # the only thing that wipes state.
        return {
            "sse_events": sse,
            "assistant_message_text": text,
        }

    flight = flights[0]
    hotel = hotels[0]
    nights = _nights_between(intent.get("check_in"), intent.get("check_out"))

    confirmation_code = f"DEMO-{uuid.uuid4().hex[:10].upper()}"
    issued_at = datetime.now(UTC).isoformat()
    expires_at = (datetime.now(UTC) + timedelta(hours=24)).isoformat()

    itinerary = {
        "schema_version": "itinerary.v1",
        "confirmation_code": confirmation_code,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "is_emulated": True,
        "travellers": intent.get("travellers"),
        "trip": {
            "origin": flight["origin"],
            "destination": flight["destination"],
            "check_in": flight["outbound_date"],
            "check_out": flight["return_date"],
            "nights": nights,
        },
        "flight": flight,
        "hotel": hotel,
        "totals": {
            "flight_usd": float(flight["price_total_usd"]),
            "hotel_usd": float(
                (hotel.get("hotel") or {}).get("price", {}).get("amount")
                if "hotel" in hotel
                else hotel.get("min_price_total_usd") or 0
            ),
            "total_usd": round(
                float(flight["price_total_usd"])
                + float(
                    (hotel.get("hotel") or {}).get("price", {}).get("amount")
                    if "hotel" in hotel
                    else hotel.get("min_price_total_usd") or 0
                ),
                2,
            ),
            "budget_usd": float(intent.get("budget_usd") or 0),
        },
    }

    text_en = _format_itinerary_text(intent, flight, hotel, nights)
    text = await _translate_message(text_en, user_language, llm)
    sse = _append_event(
        state,
        {
            "type": "itinerary.proposed",
            "schema_version": "conversation_event.v1",
            "metadata": {
                "confirmation_code": confirmation_code,
                "is_emulated": True,
                "total_usd": itinerary["totals"]["total_usd"],
                # Full structured itinerary so the side panel can show
                # the booked flight + hotel summary alongside the trip
                # context. Same shape the agent persists internally.
                "itinerary": itinerary,
            },
        },
    )
    sse = _append_event(
        {"sse_events": sse},
        {
            "type": "assistant.message",
            "schema_version": "conversation_event.v1",
            "metadata": {"text": text, "node": "compose_itinerary"},
        },
    )

    # Attribute the proposed trip to the user + surface checkout.
    conversation_id = state.get("conversation_id", "")
    user_id = user_store.user_for_conversation(conversation_id) if conversation_id else None
    if user_id:
        user_store.add_trip(
            user_id,
            {"itinerary": itinerary, "conversation_id": conversation_id},
        )

    # Checkout signal — the widget renders a green button when this
    # arrives. The agent doesn't perform the booking itself; it just
    # tells the UI that the user can now hand over their details.
    sse = _append_event(
        {"sse_events": sse},
        {
            "type": "checkout.available",
            "schema_version": "conversation_event.v1",
            "metadata": {
                "confirmation_code": confirmation_code,
                "total_usd": itinerary["totals"]["total_usd"],
                "user_id": user_id,
            },
        },
    )

    # Persistence: keep the intent on the conversation so the user can
    # iterate ("change dates", "raise budget", "different destination")
    # without re-answering every question. The widget's "New" button
    # (`startFresh`) is the only thing that wipes the conversation.
    return {
        "itinerary": itinerary,
        "assistant_message_text": text,
        "sse_events": sse,
    }
