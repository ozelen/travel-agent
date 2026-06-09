"""In-memory mock MCP client.

Returns deterministic ``succeeded`` records for the generic
:meth:`call_tool` and canned payloads for the 4 typed tool methods.
Tests that want to exercise failure paths instantiate it with a
``failures`` dict mapping tool name → error code.

Canned payloads are intentionally tiny but schema-valid so the graph
flow exercises every node without any HTTP roundtrip. See
:class:`HttpCatalogMcpClient` for the real path.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from agent_api.mcp.interface import (
    AuthPrincipal,
    CatalogMcpClient,
    McpToolCallRecord,
    McpToolError,
    McpToolTimeout,
)
from agent_api.mcp.types import (
    CatalogOfferProjection,
    FindHotelsLocalInput,
    FindHotelsLocalOutput,
    Freshness,
    LocalHotelCandidate,
    RefineSearchInput,
    RefineSearchOutput,
    SearchDestinationLiveInput,
    SearchDestinationLiveOutput,
    SearchRunState,
    ShortlistWithPricesInput,
    ShortlistWithPricesOutput,
)


class InMemoryMcpClient(CatalogMcpClient):
    """No-IO mock — records calls in :attr:`history`.

    ``failures`` maps a tool name to an error code. Codes:

    - ``timeout`` — raises :class:`McpToolTimeout`.
    - anything else — raises :class:`McpToolError` with that code.

    The typed-method surface mirrors the HTTP client; mocks just skip
    the HTTP roundtrip and return canned payloads sized to the input.
    """

    def __init__(
        self,
        *,
        failures: dict[str, str] | None = None,
        canned_candidates: list[LocalHotelCandidate] | None = None,
        canned_offers: list[CatalogOfferProjection] | None = None,
    ) -> None:
        self._failures = failures or {}
        self.history: list[McpToolCallRecord] = []
        self._canned_candidates = canned_candidates
        self._canned_offers = canned_offers

    # -- Legacy generic surface ---------------------------------------------

    async def call_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> McpToolCallRecord:
        started_at = datetime.now(UTC)
        if tool_name in self._failures:
            record = McpToolCallRecord(
                tool_call_id=f"mcp_{uuid.uuid4().hex}",
                conversation_id=conversation_id,
                turn_id=turn_id,
                audit_id=f"audit_{uuid.uuid4().hex}",
                tool_name=tool_name,
                args_schema_ref=f"catalog.{tool_name}.v1#request",
                args=args,
                auth=auth,
                status="failed",
                started_at=started_at,
                completed_at=datetime.now(UTC),
                latency_ms=1,
                metadata={"mock_error_code": self._failures[tool_name]},
            )
            self.history.append(record)
            return record

        record = McpToolCallRecord(
            tool_call_id=f"mcp_{uuid.uuid4().hex}",
            conversation_id=conversation_id,
            turn_id=turn_id,
            audit_id=f"audit_{uuid.uuid4().hex}",
            tool_name=tool_name,
            args_schema_ref=f"catalog.{tool_name}.v1#request",
            result_schema_ref=f"catalog.{tool_name}.v1#response",
            args=args,
            result_summary={"mock": True, "result_count": 0},
            auth=auth,
            status="succeeded",
            started_at=started_at,
            completed_at=datetime.now(UTC),
            latency_ms=1,
        )
        self.history.append(record)
        return record

    # -- Typed surface -------------------------------------------------------

    async def find_hotels_local(
        self,
        payload: FindHotelsLocalInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> FindHotelsLocalOutput:
        self._maybe_fail("catalog.find_hotels_local")
        candidates = (
            self._canned_candidates
            if self._canned_candidates is not None
            else _default_candidates()
        )
        self._record(
            "catalog.find_hotels_local",
            payload.model_dump(mode="json", exclude_none=True),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
            result_count=len(candidates),
        )
        return FindHotelsLocalOutput(
            candidates=candidates,
            page=payload.page,
            page_size=payload.page_size,
            total=len(candidates),
            has_more=False,
            freshness=_freshness("static"),
        )

    async def shortlist_with_prices(
        self,
        payload: ShortlistWithPricesInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> ShortlistWithPricesOutput:
        self._maybe_fail("catalog.shortlist_with_prices")
        offers = (
            self._canned_offers
            if self._canned_offers is not None
            else _default_offers(payload.currency)
        )
        self._record(
            "catalog.shortlist_with_prices",
            payload.model_dump(mode="json", exclude_none=True),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
            result_count=len(offers),
        )
        return ShortlistWithPricesOutput(
            offers=offers,
            requested_count=len(payload.hotel_natural_keys),
            returned_count=len(offers),
            no_availability=[],
            cached_hits=0,
            live_calls=len(offers),
            freshness=_freshness("live"),
            warnings=[],
        )

    async def search_destination_live(
        self,
        payload: SearchDestinationLiveInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> SearchDestinationLiveOutput:
        self._maybe_fail("catalog.search_destination_live")
        self._record(
            "catalog.search_destination_live",
            payload.model_dump(mode="json", exclude_none=True),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
            result_count=0,
        )
        return SearchDestinationLiveOutput(
            run=SearchRunState(
                search_run_id=f"srun_{uuid.uuid4().hex[:12]}",
                status="ready",
                progress_percent=100,
                total_hotels=1,
                total_offers=1,
                expires_at=datetime.now(UTC) + timedelta(minutes=15),
            ),
            partial_offers=_default_offers(payload.currency),
            freshness=_freshness("live"),
        )

    async def refine_search(
        self,
        payload: RefineSearchInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> RefineSearchOutput:
        self._maybe_fail("catalog.refine_search")
        offers = _default_offers("USD")
        self._record(
            "catalog.refine_search",
            payload.model_dump(mode="json", exclude_none=True),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
            result_count=len(offers),
        )
        return RefineSearchOutput(
            offers=offers,
            page=payload.page,
            page_size=payload.page_size,
            total=len(offers),
            has_more=False,
            freshness=_freshness("cache"),
        )

    async def close(self) -> None:
        return None

    # -- Internals -----------------------------------------------------------

    def _maybe_fail(self, tool_name: str) -> None:
        code = self._failures.get(tool_name)
        if code is None:
            return
        if code == "timeout":
            raise McpToolTimeout(message=f"mock timeout for {tool_name}")
        raise McpToolError(code=code, message=f"mock failure for {tool_name}")

    def _record(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
        result_count: int,
    ) -> None:
        now = datetime.now(UTC)
        self.history.append(
            McpToolCallRecord(
                tool_call_id=f"mcp_{uuid.uuid4().hex}",
                conversation_id=conversation_id,
                turn_id=turn_id,
                audit_id=f"audit_{uuid.uuid4().hex}",
                tool_name=tool_name,
                args_schema_ref=f"mcp_hotel_tools.json#/tools/{tool_name}/input",
                result_schema_ref=f"mcp_hotel_tools.json#/tools/{tool_name}/output",
                args=args,
                result_summary={"result_count": result_count, "mock": True},
                auth=auth,
                status="succeeded",
                started_at=now,
                completed_at=now,
                latency_ms=1,
            )
        )


# --- Canned payload helpers -------------------------------------------------


def _freshness(kind: Literal["live", "cache", "static"]) -> Freshness:
    now = datetime.now(UTC)
    return Freshness(
        captured_at=now, expires_at=now + timedelta(minutes=10), source_kind=kind
    )


def _default_candidates() -> list[LocalHotelCandidate]:
    return [
        LocalHotelCandidate(
            hotel_natural_key=f"irix:hotel:{1_000_000 + i}",
            name=name,
            stars=stars,
            country_natural_key="irix:country:1",
            city_natural_key="irix:city:42",
            latitude=lat,
            longitude=lon,
            facility_summary=["wifi", "pool"],
            category_summary=["beach"],
            distance_km=dist,
        )
        for i, (name, stars, lat, lon, dist) in enumerate(
            [
                ("Mock Beach Resort", 5, 12.345, 67.890, 0.5),
                ("Mock City Hotel", 4, 12.350, 67.900, 1.2),
                ("Mock Budget Inn", 3, 12.360, 67.920, 2.4),
            ]
        )
    ]


def _default_offers(currency: str) -> list[CatalogOfferProjection]:
    today = date.today()
    return [
        CatalogOfferProjection(
            offer_id=f"off_mock_{i}",
            product="hotel",
            hotel={
                "offer_id": f"off_mock_{i}",
                "name": name,
                "location": {
                    "name": "Mock City",
                    "country_code": "AE",
                    "city": "Mock City",
                },
                "hotel_class": stars,
                "board_basis": board,
                "check_in": today.isoformat(),
                "check_out": (today + timedelta(days=7)).isoformat(),
                "rooms": 1,
                "price": {
                    "amount": price,
                    "currency": currency,
                    "per": "total",
                    "is_indicative": False,
                },
                "refundable": refundable,
            },
            freshness=_freshness("live"),
            provider_meta={
                "provider": "mock",
                "provider_offer_id": f"mock-{i}",
            },
        )
        for i, (name, stars, board, price, refundable) in enumerate(
            [
                ("Mock Beach Resort", 5, "all_inclusive", 1250.0, True),
                ("Mock City Hotel", 4, "breakfast", 720.0, True),
                ("Mock Budget Inn", 3, "room_only", 410.0, False),
            ]
        )
    ]
