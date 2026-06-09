"""Unit tests for :class:`HttpCatalogMcpClient`.

Uses ``respx`` to mock the catalog ``/mcp/<tool>`` endpoint. Covers:

- input is serialized + sent as JSON body
- output is parsed into the right pydantic model
- 4xx mapped to :class:`McpToolError`
- 5xx mapped to :class:`McpToolUnavailable`
- timeout mapped to :class:`McpToolTimeout`
- 401/403 mapped to ``status='denied'`` audit record
- audit hook is invoked exactly once on success and once on failure
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx

from agent_api.config import CatalogMcpSettings
from agent_api.mcp.http_client import HttpCatalogMcpClient
from agent_api.mcp.interface import (
    AuthPrincipal,
    McpToolCallRecord,
    McpToolError,
    McpToolTimeout,
    McpToolUnavailable,
)
from agent_api.mcp.types import (
    CityDestination,
    CityRef,
    FindHotelsLocalInput,
    OccupancyInput,
    Room,
    ShortlistWithPricesInput,
)

BASE_URL = "http://catalog.test/mcp"
AUTH = AuthPrincipal(principal_kind="service", principal_id="test", scopes=["catalog.read"])


def _settings() -> CatalogMcpSettings:
    return CatalogMcpSettings(
        url=BASE_URL,
        timeout_seconds=5.0,
        service_token="dev-service-token",
        transport="http",
        auth_token="real-secret",
        principal_id="agent-api",
    )


def _freshness() -> dict[str, Any]:
    now = datetime.now(tz=UTC)
    return {
        "captured_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=5)).isoformat(),
        "source_kind": "live",
    }


def _candidate() -> dict[str, Any]:
    return {"hotel_natural_key": "irix:hotel:101", "name": "Mock Resort"}


@pytest.fixture
def audit_sink() -> list[McpToolCallRecord]:
    return []


@pytest.fixture
def client(audit_sink: list[McpToolCallRecord]) -> HttpCatalogMcpClient:
    async def _hook(record: McpToolCallRecord) -> None:
        audit_sink.append(record)

    return HttpCatalogMcpClient(settings=_settings(), audit_hook=_hook)


@pytest.mark.asyncio
@respx.mock
async def test_find_hotels_local_success(
    client: HttpCatalogMcpClient, audit_sink: list[McpToolCallRecord]
) -> None:
    route = respx.post(f"{BASE_URL}/catalog.find_hotels_local").mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [_candidate()],
                "page": 1,
                "page_size": 50,
                "total": 1,
                "has_more": False,
                "freshness": _freshness(),
            },
        )
    )

    payload = FindHotelsLocalInput(
        destination=CityDestination(city=CityRef(natural_key="irix:city:42"))
    )
    out = await client.find_hotels_local(
        payload, conversation_id="conv_1", turn_id="turn_1", auth=AUTH
    )

    assert route.called
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer real-secret"
    body = request.read().decode()
    assert "irix:city:42" in body
    assert len(out.candidates) == 1
    assert out.candidates[0].name == "Mock Resort"
    assert len(audit_sink) == 1
    assert audit_sink[0].status == "succeeded"
    assert audit_sink[0].tool_name == "catalog.find_hotels_local"


@pytest.mark.asyncio
@respx.mock
async def test_shortlist_with_prices_serializes_dates(
    client: HttpCatalogMcpClient,
) -> None:
    route = respx.post(f"{BASE_URL}/catalog.shortlist_with_prices").mock(
        return_value=httpx.Response(
            200,
            json={
                "offers": [],
                "requested_count": 1,
                "returned_count": 0,
                "no_availability": ["irix:hotel:101"],
                "cached_hits": 0,
                "live_calls": 1,
                "freshness": _freshness(),
                "warnings": [],
            },
        )
    )
    payload = ShortlistWithPricesInput(
        hotel_natural_keys=["irix:hotel:101"],
        check_in=date(2026, 7, 1),
        check_out=date(2026, 7, 8),
        occupancy=OccupancyInput(
            leader_nationality_iso="GB", rooms=[Room(adults=2)]
        ),
    )
    out = await client.shortlist_with_prices(
        payload, conversation_id="conv_1", turn_id="turn_1", auth=AUTH
    )
    assert route.called
    body = route.calls.last.request.read().decode()
    # Dates must serialize as ISO strings, not as Python date repr.
    assert "2026-07-01" in body
    assert "2026-07-08" in body
    assert out.returned_count == 0


@pytest.mark.asyncio
@respx.mock
async def test_4xx_raises_mcp_tool_error(
    client: HttpCatalogMcpClient, audit_sink: list[McpToolCallRecord]
) -> None:
    respx.post(f"{BASE_URL}/catalog.find_hotels_local").mock(
        return_value=httpx.Response(400, text="bad args")
    )
    payload = FindHotelsLocalInput(
        destination=CityDestination(city=CityRef(natural_key="irix:city:42"))
    )
    with pytest.raises(McpToolError) as ei:
        await client.find_hotels_local(
            payload, conversation_id="conv_1", turn_id="turn_1", auth=AUTH
        )
    assert ei.value.code == "http_400"
    assert audit_sink[0].status == "failed"


@pytest.mark.asyncio
@respx.mock
async def test_5xx_raises_unavailable(
    client: HttpCatalogMcpClient, audit_sink: list[McpToolCallRecord]
) -> None:
    respx.post(f"{BASE_URL}/catalog.find_hotels_local").mock(
        return_value=httpx.Response(503, text="down")
    )
    payload = FindHotelsLocalInput(
        destination=CityDestination(city=CityRef(natural_key="irix:city:42"))
    )
    with pytest.raises(McpToolUnavailable):
        await client.find_hotels_local(
            payload, conversation_id="conv_1", turn_id="turn_1", auth=AUTH
        )
    assert audit_sink[0].status == "failed"


@pytest.mark.asyncio
@respx.mock
async def test_timeout_raises_typed_timeout(
    client: HttpCatalogMcpClient, audit_sink: list[McpToolCallRecord]
) -> None:
    respx.post(f"{BASE_URL}/catalog.find_hotels_local").mock(
        side_effect=httpx.ReadTimeout("slow")
    )
    payload = FindHotelsLocalInput(
        destination=CityDestination(city=CityRef(natural_key="irix:city:42"))
    )
    with pytest.raises(McpToolTimeout):
        await client.find_hotels_local(
            payload, conversation_id="conv_1", turn_id="turn_1", auth=AUTH
        )
    assert audit_sink[0].status == "timed_out"


@pytest.mark.asyncio
@respx.mock
async def test_401_marks_denied(
    client: HttpCatalogMcpClient, audit_sink: list[McpToolCallRecord]
) -> None:
    respx.post(f"{BASE_URL}/catalog.find_hotels_local").mock(
        return_value=httpx.Response(401, text="nope")
    )
    payload = FindHotelsLocalInput(
        destination=CityDestination(city=CityRef(natural_key="irix:city:42"))
    )
    with pytest.raises(McpToolError) as ei:
        await client.find_hotels_local(
            payload, conversation_id="conv_1", turn_id="turn_1", auth=AUTH
        )
    assert ei.value.code == "denied"
    assert audit_sink[0].status == "denied"


@pytest.mark.asyncio
async def test_input_validation_fails_locally() -> None:
    """JSON Schema rejects malformed args before any network call."""

    client = HttpCatalogMcpClient(settings=_settings())
    # Sneak through pydantic with a forbidden value for ``leader_nationality_iso``.
    bad_args = {
        "hotel_natural_keys": ["irix:hotel:101"],
        "check_in": "2026-07-01",
        "check_out": "2026-07-08",
        "occupancy": {
            "leader_nationality_iso": "us",  # lower-case → fails pattern
            "rooms": [{"adults": 2}],
        },
    }
    with pytest.raises(McpToolError) as ei:
        await client._invoke(  # type: ignore[attr-defined]
            tool_name="catalog.shortlist_with_prices",
            args=bad_args,
            conversation_id="conv_1",
            turn_id="turn_1",
            auth=AUTH,
        )
    assert ei.value.code == "invalid_args"
