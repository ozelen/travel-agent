"""Real MCP server for Travel Catalog.

This exposes the same 4 hotel-search tools the Django ``/mcp/tools/<name>``
dispatcher exposes, but over the official Model Context Protocol — so
``langchain-mcp-adapters`` (and any other compliant MCP client) can
auto-discover and invoke them without a hand-rolled HTTP client.

Run with:

    python -m travel_catalog.mcp_server

By default listens on ``0.0.0.0:8002`` with the streamable-HTTP transport
mounted at ``/mcp``. Override via env vars ``MCP_HOST``, ``MCP_PORT``.

The catalog's existing service functions (``tool_find_hotels_local``,
``tool_shortlist_with_prices``, ``tool_search_destination_live``,
``tool_refine_search``) are reused verbatim — this module is a thin
adapter that:

1. Bootstraps Django so the ORM is available.
2. Wraps each service in a ``@mcp.tool()`` function with strict pydantic
   inputs/outputs (so the FastMCP runtime can auto-derive JSON Schemas).
3. Synthesizes a minimal ``ToolContext`` per call (the strip rules and
   audit-log writes inside the service functions stay intact).

A 5th tool, ``find_flights_stub``, gives the agent a placeholder flight
search until a real flights MCP tool lands.
"""

from __future__ import annotations

import os
from typing import Any

import django

# Django must be set up before any apps.* import.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "travel_catalog.settings.dev")
django.setup()

# ruff: noqa: E402  -- Django setup must happen before app imports
from asgiref.sync import sync_to_async

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from travel_catalog.apps.mcp_tools.authz import AuthPrincipal
from travel_catalog.apps.mcp_tools.schemas import (
    DestinationInput,
    FindHotelsLocalInput,
    FindHotelsLocalOutput,
    OccupancyInput,
    RefineFilters,
    RefineSearchInput,
    RefineSearchOutput,
    SearchDestinationLiveInput,
    SearchDestinationLiveOutput,
    ShortlistWithPricesInput,
    ShortlistWithPricesOutput,
)
from travel_catalog.apps.mcp_tools.services import (
    ToolContext,
    ToolDenied,
    ToolError,
    tool_find_hotels_local,
    tool_refine_search,
    tool_search_destination_live,
    tool_shortlist_with_prices,
)

# stateless_http=True: every POST is a self-contained MCP call. Without
# this, FastMCP requires the langchain-mcp-adapters client to establish
# and pin a session id, which it does not — clients get a 421 instead.
#
# transport_security disables FastMCP's default DNS-rebinding protection
# which whitelists only ``localhost`` / ``127.0.0.1`` as Host headers.
# Inside docker compose the client reaches us as ``travel-catalog-mcp:8002``
# and we would reject it with 421. The agent network is private; in
# production a proper reverse proxy + Host header allowlist replaces this.
mcp = FastMCP(
    "travel-catalog",
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=False,
    ),
)


def _ctx() -> ToolContext:
    """Synth a minimal ToolContext.

    Real per-conversation context (conversation_id, turn_id, principal)
    will be plumbed once we add MCP-side auth — for the lightweight agent
    setup we run with an open service principal and the catalog service
    functions fill in synthetic audit_id / tool_call_id as needed.
    """

    import uuid

    return ToolContext(
        conversation_id="",
        turn_id="",
        tool_call_id=f"tc_{uuid.uuid4().hex}",
        audit_id=f"aud_{uuid.uuid4().hex}",
        principal=AuthPrincipal(
            principal_kind="service", principal_id="mcp-server", scopes=["catalog.read"]
        ),
    )


def _to_jsonable(model: Any) -> dict[str, Any]:
    """Pydantic → JSON-friendly dict using mode='json' so dates/datetimes
    serialize as strings (LangChain tool dispatch expects JSON values)."""

    if hasattr(model, "model_dump"):
        return model.model_dump(mode="json", exclude_none=False)
    if isinstance(model, dict):
        return model
    raise TypeError(f"unexpected tool output: {type(model)!r}")


def _err(code: str, message: str) -> dict[str, Any]:
    """Return a structured error as a normal tool result.

    Raising inside a ``@mcp.tool()`` propagates up through
    ``langchain-mcp-adapters`` as a ``ToolException``, which the agent
    DOES NOT convert to a tool-response message. That leaves the chat
    history with an unmatched ``tool_call_id`` and OpenAI 400s the next
    turn with "tool_calls must be followed by tool messages". Returning
    the error as a normal dict keeps the history valid and lets the LLM
    explain the failure to the user instead.
    """

    return {"error": {"code": code, "message": message}}


# --- the 4 catalog tools ---------------------------------------------------


@mcp.tool()
async def find_hotels_local(
    destination: DestinationInput,
    min_class: int | None = None,
    max_class: int | None = None,
    facility_ids: list[int] | None = None,
    category_ids: list[int] | None = None,
    name_contains: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """Cold lookup over the catalog (no IRIX call).

    Returns ranked hotel candidates filtered by class, location (city /
    geofence / accommodation list), and optional facility/category
    enrichment. Sub-50ms for city-scoped queries.
    """

    # The catalog input model requires list[int] (no None). Drop None-valued
    # optional fields so its defaults (empty list) kick in.
    init_kwargs: dict[str, Any] = {
        "destination": destination,
        "page": page,
        "page_size": page_size,
    }
    if min_class is not None:
        init_kwargs["min_class"] = min_class
    if max_class is not None:
        init_kwargs["max_class"] = max_class
    if facility_ids is not None:
        init_kwargs["facility_ids"] = facility_ids
    if category_ids is not None:
        init_kwargs["category_ids"] = category_ids
    if name_contains is not None:
        init_kwargs["name_contains"] = name_contains
    payload = FindHotelsLocalInput(**init_kwargs)
    try:
        out: FindHotelsLocalOutput = await sync_to_async(tool_find_hotels_local, thread_sensitive=False)(_ctx(), payload.model_dump(mode="json"))
    except ToolDenied as denied:
        return _err("denied", str(denied))
    except ToolError as err:
        return _err(err.code, err.message)
    except Exception as exc:  # noqa: BLE001
        return _err("unexpected", f"{type(exc).__name__}: {exc}")
    return _to_jsonable(out)


@mcp.tool()
async def shortlist_with_prices(
    hotel_natural_keys: list[str],
    check_in: str,
    check_out: str,
    occupancy: OccupancyInput,
    currency: str = "USD",
    max_price_per_night: float | None = None,
    board_basis: list[str] | None = None,
    refundable_only: bool = False,
    timeout_seconds: int = 15,
) -> dict[str, Any]:
    """Live shortlist: given up to 200 hotel natural keys + dates + occupancy,
    returns prices/availability via IRIX (cached when hot)."""

    payload = ShortlistWithPricesInput(
        hotel_natural_keys=hotel_natural_keys,
        check_in=check_in,  # type: ignore[arg-type]
        check_out=check_out,  # type: ignore[arg-type]
        occupancy=occupancy,
        currency=currency,
        max_price_per_night=max_price_per_night,
        board_basis=board_basis,
        refundable_only=refundable_only,
        timeout_seconds=timeout_seconds,
    )
    try:
        out: ShortlistWithPricesOutput = await sync_to_async(
            tool_shortlist_with_prices, thread_sensitive=False
        )(_ctx(), payload.model_dump(mode="json"))
    except ToolDenied as denied:
        return _err("denied", str(denied))
    except ToolError as err:
        return _err(err.code, err.message)
    except Exception as exc:  # noqa: BLE001
        return _err("unexpected", f"{type(exc).__name__}: {exc}")
    return _to_jsonable(out)


@mcp.tool()
async def search_destination_live(
    destination: DestinationInput,
    check_in: str,
    check_out: str,
    occupancy: OccupancyInput,
    currency: str = "USD",
    language: str = "en_GB",
    wait_for_ready: bool = False,
    timeout_seconds: int = 20,
    sort: str = "price",
) -> dict[str, Any]:
    """Start a live IRIX search by destination (city / geofence / region /
    location). Returns a catalog-side ``search_run_id`` the agent can refine."""

    payload = SearchDestinationLiveInput(
        destination=destination,
        check_in=check_in,  # type: ignore[arg-type]
        check_out=check_out,  # type: ignore[arg-type]
        occupancy=occupancy,
        currency=currency,
        language=language,
        wait_for_ready=wait_for_ready,
        timeout_seconds=timeout_seconds,
        sort=sort,  # type: ignore[arg-type]
    )
    try:
        out: SearchDestinationLiveOutput = await sync_to_async(
            tool_search_destination_live, thread_sensitive=False
        )(_ctx(), payload.model_dump(mode="json"))
    except ToolDenied as denied:
        return _err("denied", str(denied))
    except ToolError as err:
        return _err(err.code, err.message)
    except Exception as exc:  # noqa: BLE001
        return _err("unexpected", f"{type(exc).__name__}: {exc}")
    return _to_jsonable(out)


@mcp.tool()
async def refine_search(
    search_run_id: str,
    filters: RefineFilters | None = None,
    sort: str = "price",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Apply post-search filters on a live search_run_id. Never starts a
    new IRIX search — paginates / filters the existing srk result set."""

    payload = RefineSearchInput(
        search_run_id=search_run_id,  # type: ignore[arg-type]
        filters=filters,
        sort=sort,  # type: ignore[arg-type]
        page=page,
        page_size=page_size,
    )
    try:
        out: RefineSearchOutput = await sync_to_async(tool_refine_search, thread_sensitive=False)(_ctx(), payload.model_dump(mode="json"))
    except ToolDenied as denied:
        return _err("denied", str(denied))
    except ToolError as err:
        return _err(err.code, err.message)
    except Exception as exc:  # noqa: BLE001
        return _err("unexpected", f"{type(exc).__name__}: {exc}")
    return _to_jsonable(out)


# --- 5th tool: flights stub (no real flights provider yet) -----------------


@mcp.tool()
async def find_flights_stub(
    origin: str,
    destination: str,
    check_in: str,
    check_out: str,
    adults: int = 2,
    children: int = 0,
    budget_usd: float | None = None,
) -> dict[str, Any]:
    """Stub flight search. Returns 3 deterministic options shaped by the
    trip intent so the demo end-to-end works without a real flights
    provider integration. Replace with a real catalog.flights tool when
    one lands.
    """

    o = (origin or "JFK").upper()[:3]
    d = (destination or "IST").upper()[:3]
    pax = max(1, adults + (children or 0))
    base = max(180.0, min(650.0, (budget_usd or 2000.0) * 0.18 / max(1, pax)))
    return {
        "flights": [
            {
                "flight_id": f"FL_{o}{d}_economy_2stops",
                "carrier": "QR",
                "carrier_name": "Qatar Airways",
                "origin": o,
                "destination": d,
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
                "flight_id": f"FL_{o}{d}_economy_1stop",
                "carrier": "TK",
                "carrier_name": "Turkish Airlines",
                "origin": o,
                "destination": d,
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
                "flight_id": f"FL_{o}{d}_economy_nonstop",
                "carrier": "TK",
                "carrier_name": "Turkish Airlines",
                "origin": o,
                "destination": d,
                "stops": 0,
                "duration_hours": 10,
                "outbound_date": check_in,
                "return_date": check_out,
                "cabin": "economy",
                "refundable": True,
                "price_per_pax_usd": round(base * 1.9, 2),
                "price_total_usd": round(base * 1.9 * pax, 2),
            },
        ],
        "is_stub": True,
    }


# --- 6th tool: emulated booking ------------------------------------------


@mcp.tool()
async def emulate_booking(
    travellers: dict[str, int],
    flight: dict[str, Any],
    hotel: dict[str, Any],
    budget_usd: float | None = None,
) -> dict[str, Any]:
    """Emulate a booking. Picks no real provider — produces a confirmation
    code, total, and structured itinerary the chat widget can render. No
    real funds are moved; no real prebook is held. The agent should ONLY
    call this after the user explicitly confirms a flight + hotel pair.
    """

    import uuid
    from datetime import UTC, datetime, timedelta

    flight_total = float(flight.get("price_total_usd", 0) or 0)
    hotel_total = float(
        (hotel.get("hotel") or {}).get("price", {}).get("amount")
        if "hotel" in hotel
        else hotel.get("min_price_total_usd", 0) or 0
    )
    total = round(flight_total + hotel_total, 2)
    confirmation = f"DEMO-{uuid.uuid4().hex[:10].upper()}"
    now = datetime.now(UTC)
    return {
        "schema_version": "itinerary.v1",
        "is_emulated": True,
        "confirmation_code": confirmation,
        "issued_at": now.isoformat(),
        "expires_at": (now + timedelta(hours=24)).isoformat(),
        "travellers": travellers,
        "flight": flight,
        "hotel": hotel,
        "totals": {
            "flight_usd": flight_total,
            "hotel_usd": hotel_total,
            "total_usd": total,
            "budget_usd": float(budget_usd or 0),
            "delta_usd": round((budget_usd or 0) - total, 2) if budget_usd else None,
        },
    }


if __name__ == "__main__":  # pragma: no cover - operational entrypoint
    host = os.environ.get("MCP_HOST", "0.0.0.0")  # noqa: S104  -- container, bind to all
    port = int(os.environ.get("MCP_PORT", "8002"))
    mcp.settings.host = host
    mcp.settings.port = port
    # Streamable HTTP keeps the connection persistent and lets MCP send
    # progress updates / partial results back during a tool call. Mounted
    # at /mcp by default; langchain-mcp-adapters expects that path.
    mcp.run(transport="streamable-http")
