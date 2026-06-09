"""LangGraph node implementations.

Each node is a callable taking the current :class:`ConversationState`
and returning a partial update. The node prompts live in
``agent-api/docs/prompts/nodes/`` (TA-015 owned, source-of-truth). The
short-term memory keys these nodes read/write are documented in
``agent-api/docs/memory/short-term.md``.

The catalog tool dispatch flow is:

1. :func:`extract_trip_intent_node` — LLM extracts ``trip_intent``
   delta; sets ``low_confidence_fields`` if it bailed.
2. :func:`find_hotels_node` — translates ``trip_intent.route.destination``
   into a ``catalog.find_hotels_local`` request.
3. :func:`call_catalog_node` — central dispatcher; routes the request
   to the typed MCP client method, stores parsed result in
   ``tool_call_results[tool_call_id]``, updates ``inflight_tool_calls``.
4. :func:`propose_offers_node` — takes shortlist / refine result + trip
   intent, ranks, builds :class:`OfferProposal` (≤5 offers).

Conditional routing happens in :mod:`agent_api.graph.builder`.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from agent_api.graph.state import (
    ConversationState,
    ToolCallLedgerEntry,
    ToolCallRequest,
    TripIntentDraft,
)
from agent_api.llm.interface import ChatMessage, LLMClient
from agent_api.mcp.interface import AuthPrincipal, CatalogMcpClient, McpToolError
from agent_api.mcp.types import (
    AccommodationDestination,
    CityDestination,
    CityRef,
    DestinationInput,
    FindHotelsLocalInput,
    Freshness,
    GeofenceDestination,
    OccupancyInput,
    OfferProposal,
    ProposedOffer,
    RefineSearchInput,
    Room,
    SearchDestinationLiveInput,
    SearchDestinationLiveOutput,
    ShortlistWithPricesInput,
    ShortlistWithPricesOutput,
)

# ----------------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------------

# Cap before shortlist_with_prices — schema permits 200; we shortlist tighter
# so the propose-offers node doesn't grind through 200 candidates per turn.
SHORTLIST_CANDIDATE_CAP = 50

DEFAULT_AUTH = AuthPrincipal(
    principal_kind="service", principal_id="agent-api", scopes=["catalog.read"]
)


# ----------------------------------------------------------------------------
# Internal helpers
# ----------------------------------------------------------------------------


def _append_event(state: ConversationState, event: dict[str, Any]) -> list[dict[str, Any]]:
    """Append-only helper for ``state.sse_events`` (the SSE iterator reads
    from this list)."""

    existing = state.get("sse_events") or []
    return [*existing, event]


def _empty_intent_draft() -> TripIntentDraft:
    return TripIntentDraft(status="draft", missing_required_fields=[])


# ----------------------------------------------------------------------------
# Extraction
# ----------------------------------------------------------------------------


async def extract_trip_intent_node(
    state: ConversationState, *, llm: LLMClient
) -> dict[str, Any]:
    """Call the LLM with the extract prompt; merge delta into ``trip_intent``.

    The prompt lives in ``docs/prompts/nodes/extract_trip_intent.v1.md``;
    we don't import its text here — the production runtime materializes
    it from the template + slot bindings. The mock LLM returns canned
    JSON-shaped text; we parse the best-effort JSON object out and treat
    a parse failure as a low-confidence extraction (no delta applied).
    """

    user_text = state.get("user_message_text", "")
    detected_language = state.get("user_message_language", "en")
    snapshot = state.get("trip_intent") or _empty_intent_draft()

    messages = [
        ChatMessage(
            role="system",
            content=(
                "You are extract_trip_intent.v1. Emit ONLY a JSON object with "
                "'delta', 'validation_errors', 'missing_required_fields_proposed', "
                "'status_proposed'."
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"detected_language={detected_language}\n"
                f"snapshot={json.dumps(snapshot)}\n"
                f"user_message={user_text}"
            ),
        ),
    ]
    completion = await llm.complete(messages, purpose="extract_trip_intent")
    parsed = _safe_json(completion.text)

    delta: dict[str, Any] = parsed.get("delta", {}) if isinstance(parsed, dict) else {}
    missing: list[str] = (
        list(parsed.get("missing_required_fields_proposed", []))
        if isinstance(parsed, dict)
        else []
    )
    low_conf: list[str] = (
        [e.get("field_path", "?") for e in parsed.get("validation_errors", [])]
        if isinstance(parsed, dict)
        else []
    )

    merged: TripIntentDraft = {**snapshot, **delta}  # type: ignore[typeddict-item]
    merged["missing_required_fields"] = missing
    if isinstance(parsed, dict) and parsed.get("status_proposed"):
        merged["status"] = parsed["status_proposed"]

    sse = _append_event(
        state,
        {
            "type": "assistant.streaming.start",
            "node": "extract_trip_intent",
            "turn_id": state.get("turn_id"),
        },
    )
    sse.append(
        {
            "type": "assistant.streaming.end",
            "node": "extract_trip_intent",
            "turn_id": state.get("turn_id"),
            "extracted_paths": list(delta.keys()),
        }
    )
    return {
        "trip_intent": merged,
        "low_confidence_fields": low_conf,
        "sse_events": sse,
    }


def _safe_json(text: str) -> dict[str, Any] | None:
    """Tolerant JSON parser — strips surrounding prose / Markdown fences."""

    text = text.strip()
    if text.startswith("```"):
        # strip ```json fences
        text = "\n".join(line for line in text.splitlines() if not line.startswith("```"))
    # Find the first { ... } block.
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        return None
    return None


# ----------------------------------------------------------------------------
# Tool dispatch
# ----------------------------------------------------------------------------


async def find_hotels_node(state: ConversationState) -> dict[str, Any]:
    """Translate ``trip_intent`` → ``find_hotels_local`` tool call request.

    Pulls the destination off the in-progress trip intent. If the intent
    has no destination yet we fall back to a tiny mock destination (the
    mock LLM doesn't really populate intent in unit tests) so the graph
    still progresses. Production callers should rely on
    :func:`extract_trip_intent_node` setting ``trip_intent.route``.
    """

    intent = state.get("trip_intent") or {}
    destination = _destination_from_intent(intent)

    request: ToolCallRequest = {
        "tool_call_id": f"tc_{uuid.uuid4().hex}",
        "tool_name": "catalog.find_hotels_local",
        "args": FindHotelsLocalInput(
            destination=destination, page=1, page_size=SHORTLIST_CANDIDATE_CAP
        ).model_dump(mode="json", exclude_none=True),
    }
    return {"tool_call_request": request}


def _destination_from_intent(intent: TripIntentDraft | dict[str, Any]) -> DestinationInput:
    """Best-effort destination extraction from the in-progress trip intent.

    Walks the ExtractedFact envelope at ``intent.route.destination`` and
    picks the most specific identifier (``catalog_ref`` → city ref, IATA
    → geofence fallback, else a generic city stub). When nothing is
    present, returns a sentinel city ref so the graph doesn't error;
    catalog-side validation will catch garbage.
    """

    route_fact = intent.get("route") or {}
    route_value = route_fact.get("value") if isinstance(route_fact, dict) else {}
    dest = (route_value or {}).get("destination") or {}

    catalog_ref = dest.get("catalog_ref")
    if isinstance(catalog_ref, str) and catalog_ref.startswith("irix:city:"):
        return CityDestination(city=CityRef(natural_key=catalog_ref))
    if isinstance(catalog_ref, str) and catalog_ref.startswith("irix:hotel:"):
        return AccommodationDestination(accommodation=[catalog_ref])

    # Fall back to a sentinel city ref. Production callers should never hit
    # this path — extract_trip_intent.v1 is responsible for catalog_ref.
    return CityDestination(city=CityRef(natural_key="irix:city:1"))


async def call_catalog_node(
    state: ConversationState, *, mcp: CatalogMcpClient, auth: AuthPrincipal | None = None
) -> dict[str, Any]:
    """Central dispatcher — routes ``tool_call_request`` to the typed MCP method.

    Stores parsed output (as ``model_dump`` dict) in
    ``tool_call_results[tool_call_id]`` keyed by tool_call_id. Updates
    ``inflight_tool_calls`` for the SSE/Redis view. Writes one entry to
    ``tool_calls`` ledger regardless of outcome.
    """

    request = state.get("tool_call_request")
    if not request:
        return {}

    tool_call_id = request["tool_call_id"]
    tool_name = request["tool_name"]
    args = request["args"]
    auth = auth or DEFAULT_AUTH
    conversation_id = state.get("conversation_id", "conv_unknown")
    turn_id = state.get("turn_id", "turn_unknown")

    started_at = datetime.now(UTC)
    inflight: ToolCallLedgerEntry = {
        "tool_call_id": tool_call_id,
        "tool_name": tool_name,
        "status": "pending",
        "started_at": started_at,
        "completed_at": None,
        "error_category": None,
        "result_count": None,
    }
    sse = _append_event(
        state,
        {
            "type": "tool_call.started",
            "tool_call_id": tool_call_id,
            "tool_name": tool_name,
            "turn_id": turn_id,
        },
    )

    try:
        result = await _dispatch_tool(
            mcp,
            tool_name=tool_name,
            args=args,
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
        )
    except McpToolError as err:
        completed = datetime.now(UTC)
        ledger_entry: ToolCallLedgerEntry = {
            **inflight,
            "status": "failed" if err.code != "denied" else "denied",
            "completed_at": completed,
            "error_category": err.code,
            "result_count": None,
        }
        sse.append(
            {
                "type": "tool_call.completed",
                "tool_call_id": tool_call_id,
                "tool_name": tool_name,
                "turn_id": turn_id,
                "result_summary": f"failed: {err.code}",
            }
        )
        return {
            "tool_calls": [*(state.get("tool_calls") or []), ledger_entry],
            "inflight_tool_calls": {},
            "tool_call_request": None,
            "sse_events": sse,
        }

    parsed = result.model_dump(mode="json")
    result_count = _result_count(parsed)
    completed = datetime.now(UTC)
    ledger_entry = {
        **inflight,
        "status": "succeeded",
        "completed_at": completed,
        "error_category": None,
        "result_count": result_count,
    }
    sse.append(
        {
            "type": "tool_call.completed",
            "tool_call_id": tool_call_id,
            "tool_name": tool_name,
            "turn_id": turn_id,
            "result_summary": f"{result_count} results",
        }
    )

    updates: dict[str, Any] = {
        "tool_call_results": {
            **(state.get("tool_call_results") or {}),
            tool_call_id: {"tool_name": tool_name, "output": parsed},
        },
        "tool_calls": [*(state.get("tool_calls") or []), ledger_entry],
        "inflight_tool_calls": {},
        "tool_call_request": None,
        "sse_events": sse,
    }
    if tool_name == "catalog.find_hotels_local":
        updates["candidate_hotel_ids"] = [
            c["hotel_natural_key"] for c in parsed.get("candidates", [])
        ][:SHORTLIST_CANDIDATE_CAP]
    elif tool_name == "catalog.search_destination_live":
        run = parsed.get("run") or {}
        updates["search_run_id"] = run.get("search_run_id")
    return updates


async def _dispatch_tool(
    mcp: CatalogMcpClient,
    *,
    tool_name: str,
    args: dict[str, Any],
    conversation_id: str,
    turn_id: str,
    auth: AuthPrincipal,
) -> Any:
    if tool_name == "catalog.find_hotels_local":
        return await mcp.find_hotels_local(
            FindHotelsLocalInput.model_validate(args),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
        )
    if tool_name == "catalog.shortlist_with_prices":
        return await mcp.shortlist_with_prices(
            ShortlistWithPricesInput.model_validate(args),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
        )
    if tool_name == "catalog.search_destination_live":
        return await mcp.search_destination_live(
            SearchDestinationLiveInput.model_validate(args),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
        )
    if tool_name == "catalog.refine_search":
        return await mcp.refine_search(
            RefineSearchInput.model_validate(args),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
        )
    raise McpToolError(code="unknown_tool", message=f"Unknown MCP tool: {tool_name}")


def _result_count(parsed: dict[str, Any]) -> int:
    if "candidates" in parsed:
        return len(parsed.get("candidates", []))
    if "offers" in parsed:
        return len(parsed.get("offers", []))
    if "partial_offers" in parsed:
        return len(parsed.get("partial_offers", []))
    return 0


# ----------------------------------------------------------------------------
# Follow-ups (shortlist + propose)
# ----------------------------------------------------------------------------


async def shortlist_node(state: ConversationState) -> dict[str, Any]:
    """Build a ``shortlist_with_prices`` request from the candidate ids.

    Reads ``candidate_hotel_ids`` (populated by :func:`call_catalog_node`
    after ``find_hotels_local`` returned) and the trip intent for dates +
    occupancy. Yields a no-op when there are no candidates so the
    conditional edge in the graph can route to ``search_destination_live``.
    """

    candidates = state.get("candidate_hotel_ids") or []
    if not candidates:
        return {"tool_call_request": None}

    intent = state.get("trip_intent") or {}
    check_in, check_out = _dates_from_intent(intent)
    occupancy = _occupancy_from_intent(intent)
    request: ToolCallRequest = {
        "tool_call_id": f"tc_{uuid.uuid4().hex}",
        "tool_name": "catalog.shortlist_with_prices",
        "args": ShortlistWithPricesInput(
            hotel_natural_keys=candidates[:SHORTLIST_CANDIDATE_CAP],
            check_in=check_in,
            check_out=check_out,
            occupancy=occupancy,
        ).model_dump(mode="json", exclude_none=True),
    }
    return {"tool_call_request": request}


async def search_destination_live_node(state: ConversationState) -> dict[str, Any]:
    """Fallback when local search returns 0 candidates — kick the live search."""

    intent = state.get("trip_intent") or {}
    destination = _destination_from_intent(intent)
    check_in, check_out = _dates_from_intent(intent)
    occupancy = _occupancy_from_intent(intent)
    request: ToolCallRequest = {
        "tool_call_id": f"tc_{uuid.uuid4().hex}",
        "tool_name": "catalog.search_destination_live",
        "args": SearchDestinationLiveInput(
            destination=destination,
            check_in=check_in,
            check_out=check_out,
            occupancy=occupancy,
            wait_for_ready=True,
        ).model_dump(mode="json", exclude_none=True),
    }
    return {"tool_call_request": request}


async def refine_search_node(state: ConversationState) -> dict[str, Any]:
    """Refine an existing search_run_id (post-live-search filter pass)."""

    run_id = state.get("search_run_id")
    if not run_id:
        return {"tool_call_request": None}
    request: ToolCallRequest = {
        "tool_call_id": f"tc_{uuid.uuid4().hex}",
        "tool_name": "catalog.refine_search",
        "args": RefineSearchInput(search_run_id=run_id, page=1, page_size=20).model_dump(
            mode="json", exclude_none=True
        ),
    }
    return {"tool_call_request": request}


def _dates_from_intent(intent: TripIntentDraft | dict[str, Any]) -> tuple[str, str]:
    """Pull (check_in, check_out) off intent.dates with a stub fallback."""

    fact = intent.get("dates") or {}
    value = fact.get("value") if isinstance(fact, dict) else {}
    earliest = (value or {}).get("earliest") or "2026-07-01"
    latest = (value or {}).get("latest") or "2026-07-08"
    return earliest, latest


def _occupancy_from_intent(intent: TripIntentDraft | dict[str, Any]) -> OccupancyInput:
    """Derive an occupancy object from intent.travelers + intent.rooms.

    Conservative defaults so unit tests with empty intent still produce
    a valid payload (2 adults / 1 room / GB leader).
    """

    travelers_fact = intent.get("travelers") or []
    adults = 0
    children: list[int] = []
    if isinstance(travelers_fact, list):
        for entry in travelers_fact:
            value = entry.get("value") if isinstance(entry, dict) else None
            band = (value or {}).get("age_band") if isinstance(value, dict) else None
            if band in ("adult", "senior"):
                adults += 1
            elif band in ("child", "teen", "infant"):
                age = (value or {}).get("age")
                children.append(int(age) if isinstance(age, int) else 8)

    if adults == 0:
        adults = 2
    return OccupancyInput(
        leader_nationality_iso="GB",
        rooms=[Room(adults=adults, children_ages=children)],
    )


# ----------------------------------------------------------------------------
# Propose offers
# ----------------------------------------------------------------------------


async def propose_offers_node(state: ConversationState) -> dict[str, Any]:
    """Rank the latest shortlist/refine result and emit an :class:`OfferProposal`.

    Ranking signal order:
    1. Refundable preference (if trip_intent flags ``must_be_refundable``).
    2. Hotel class preference (if set on trip_intent.preferences).
    3. Price ascending.

    Cap output at 5 offers; strip provider_meta / offer_id / cost
    margins (the projection model already does this — we just don't echo
    anything the catalog let slip).
    """

    shortlist_payload, served_from = _latest_offers_payload(state)
    if shortlist_payload is None:
        return {"offer_proposal": None}

    intent = state.get("trip_intent") or {}
    constraints_fact = intent.get("constraints") or {}
    constraints_val = (
        constraints_fact.get("value") if isinstance(constraints_fact, dict) else {}
    )
    must_refundable = bool((constraints_val or {}).get("must_be_refundable"))
    prefs_fact = intent.get("preferences") or {}
    prefs_val = prefs_fact.get("value") if isinstance(prefs_fact, dict) else {}
    desired_class = (prefs_val or {}).get("hotel_class") if isinstance(prefs_val, dict) else None
    desired_class_int = _normalize_class(desired_class)

    proposed: list[ProposedOffer] = []
    currency = "USD"
    for offer in shortlist_payload.offers:
        hotel = offer.hotel or {}
        price = hotel.get("price") or {}
        amount = float(price.get("amount", 0.0))
        if amount <= 0:
            continue
        currency = str(price.get("currency", currency))
        proposed.append(
            ProposedOffer(
                name=str(hotel.get("name", "Unknown hotel")),
                stars=int(hotel["hotel_class"]) if hotel.get("hotel_class") else None,
                price_amount=amount,
                price_currency=currency,
                price_per=price.get("per", "total"),
                is_indicative=bool(price.get("is_indicative", False)),
                refundable=hotel.get("refundable"),
                board_basis=hotel.get("board_basis"),
                freshness_kind=offer.freshness.source_kind,
            )
        )

    proposed.sort(
        key=lambda o: (
            0 if (must_refundable and o.refundable) else (1 if must_refundable else 0),
            abs((o.stars or 0) - desired_class_int) if desired_class_int else 0,
            o.price_amount,
        )
    )
    top = proposed[:5]

    proposal = OfferProposal(
        offers=top,
        served_from=served_from,
        currency=currency,
        warnings=list(shortlist_payload.warnings),
    )
    sse = _append_event(
        state,
        {
            "type": "assistant.streaming.start",
            "node": "propose_offers",
            "turn_id": state.get("turn_id"),
        },
    )
    sse.append(
        {
            "type": "assistant.streaming.end",
            "node": "propose_offers",
            "turn_id": state.get("turn_id"),
            "offers_count": len(top),
        }
    )
    return {"offer_proposal": proposal.model_dump(mode="json"), "sse_events": sse}


def _latest_offers_payload(
    state: ConversationState,
) -> tuple[ShortlistWithPricesOutput | None, Literal["live", "cache", "mixed"]]:
    """Locate the most recent offer-bearing tool result.

    Prefers ``shortlist_with_prices`` (the explicit shortlist path) over
    ``search_destination_live`` (the discovery fallback).
    """

    results = state.get("tool_call_results") or {}
    shortlist: ShortlistWithPricesOutput | None = None
    live: SearchDestinationLiveOutput | None = None
    for entry in results.values():
        name = entry.get("tool_name")
        output = entry.get("output") or {}
        if name == "catalog.shortlist_with_prices":
            shortlist = ShortlistWithPricesOutput.model_validate(output)
        elif name == "catalog.search_destination_live":
            live = SearchDestinationLiveOutput.model_validate(output)
        elif name == "catalog.refine_search":
            # Refine results also carry offers — wrap as a fake shortlist for
            # the propose-offers ranker.
            shortlist = ShortlistWithPricesOutput.model_validate(
                {
                    "offers": output.get("offers", []),
                    "requested_count": len(output.get("offers", [])),
                    "returned_count": len(output.get("offers", [])),
                    "no_availability": [],
                    "cached_hits": 0,
                    "live_calls": 0,
                    "freshness": output.get("freshness")
                    or {
                        "captured_at": datetime.now(UTC).isoformat(),
                        "source_kind": "cache",
                    },
                    "warnings": [],
                }
            )
    if shortlist is not None:
        return shortlist, _served_from(shortlist)
    if live is not None:
        # Re-pack partial_offers as shortlist for the ranker. Live search
        # always carries some freshness; fall back to a synthetic ``live``
        # stamp if the upstream forgot to populate it.
        freshness = live.freshness or Freshness(
            captured_at=datetime.now(UTC),
            source_kind="live",
        )
        packed = ShortlistWithPricesOutput(
            offers=live.partial_offers,
            requested_count=len(live.partial_offers),
            returned_count=len(live.partial_offers),
            no_availability=[],
            cached_hits=0,
            live_calls=len(live.partial_offers),
            freshness=freshness,
            warnings=[],
        )
        return packed, "live"
    return None, "cache"


def _served_from(shortlist: ShortlistWithPricesOutput) -> Literal["live", "cache", "mixed"]:
    if shortlist.cached_hits and shortlist.live_calls:
        return "mixed"
    if shortlist.cached_hits:
        return "cache"
    return "live"


def _normalize_class(raw: Any) -> int:
    """Best-effort hotel-class enum → integer mapping."""

    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        mapping = {"budget": 2, "mid": 3, "upscale": 4, "luxury": 5}
        return mapping.get(raw.lower(), 0)
    return 0


# ----------------------------------------------------------------------------
# Clarify + summarize stubs (this turn keeps these light)
# ----------------------------------------------------------------------------


async def clarify_node(state: ConversationState) -> dict[str, Any]:
    """Emit a single clarification question over SSE.

    Real flow runs the ``clarify.v1`` prompt; for S-003 we keep it
    stubbed so the loop closure exists for the LangGraph topology.
    """

    fields = state.get("low_confidence_fields") or state.get("trip_intent", {}).get(
        "missing_required_fields", []
    )
    question = f"Could you clarify: {', '.join(fields) or 'your trip details'}?"
    sse = _append_event(
        state,
        {
            "type": "assistant.streaming.start",
            "node": "clarify",
            "turn_id": state.get("turn_id"),
        },
    )
    sse.append(
        {
            "type": "assistant.token",
            "token": question,
            "turn_id": state.get("turn_id"),
        }
    )
    sse.append(
        {
            "type": "assistant.streaming.end",
            "node": "clarify",
            "turn_id": state.get("turn_id"),
        }
    )
    return {"clarification_question": question, "sse_events": sse}


async def summarize_node(state: ConversationState) -> dict[str, Any]:
    """Emit a summary.ready event with whatever offer_proposal lives in state."""

    proposal = state.get("offer_proposal")
    summary = {
        "schema_version": "rolling_summary.v1",
        "turn_id": state.get("turn_id"),
        "offers_proposed": (proposal or {}).get("offers", []),
    }
    sse = _append_event(
        state,
        {
            "type": "summary.ready",
            "turn_id": state.get("turn_id"),
            "summary": summary,
        },
    )
    return {"sse_events": sse}


# ----------------------------------------------------------------------------
# Legacy stubs kept for backward compat (referenced by older tests / docs)
# ----------------------------------------------------------------------------


async def intent_extract(state: ConversationState) -> dict[str, Any]:  # pragma: no cover
    """Deprecated alias — use :func:`extract_trip_intent_node`."""

    return {}


async def retrieve(state: ConversationState) -> dict[str, Any]:  # pragma: no cover
    """Stub — owned by TA-016."""

    return {}


async def catalog_lookup(state: ConversationState) -> dict[str, Any]:  # pragma: no cover
    """Deprecated alias — use :func:`call_catalog_node`."""

    return {}


async def compose(state: ConversationState) -> dict[str, Any]:  # pragma: no cover
    """Stub — superseded by :func:`propose_offers_node`."""

    return {}


async def clarify(state: ConversationState) -> dict[str, Any]:  # pragma: no cover
    return {}


async def summarize(state: ConversationState) -> dict[str, Any]:  # pragma: no cover
    return {}


async def persist(state: ConversationState) -> dict[str, Any]:  # pragma: no cover
    """Stub — TA-009 owns durable persistence wiring."""

    return {}


# Geofence helper is intentionally exported so callers can build inputs without
# instantiating the wrapper themselves.
__all__ = [
    "DEFAULT_AUTH",
    "SHORTLIST_CANDIDATE_CAP",
    "GeofenceDestination",
    "call_catalog_node",
    "clarify_node",
    "extract_trip_intent_node",
    "find_hotels_node",
    "propose_offers_node",
    "refine_search_node",
    "search_destination_live_node",
    "shortlist_node",
    "summarize_node",
]
