"""End-to-end LangGraph search flow with mocked LLM + respx-mocked catalog.

Exercises the graph topology from
:func:`agent_api.graph.builder.build_graph` and asserts the state
transitions plus the SSE event sequence the chat widget would receive.

This test does NOT require Postgres or Redis — it stays a pure async
integration test. It overrides the per-layer ``_skip_when_no_infra``
fixture from ``tests/integration/conftest.py``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx

from agent_api.config import CatalogMcpSettings
from agent_api.graph.builder import build_graph
from agent_api.llm.mock import MockLLMClient
from agent_api.mcp.http_client import HttpCatalogMcpClient
from agent_api.mcp.interface import AuthPrincipal

BASE_URL = "http://catalog.test/mcp"
AUTH = AuthPrincipal(principal_kind="service", principal_id="test", scopes=["catalog.read"])


@pytest.fixture(autouse=True)
def _enable_integration() -> None:
    """Override the parent-conftest skip — this test is self-contained."""
    return


def _freshness(kind: str = "live") -> dict[str, Any]:
    now = datetime.now(tz=UTC)
    return {
        "captured_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=5)).isoformat(),
        "source_kind": kind,
    }


def _offer(name: str, price: float, refundable: bool, stars: int) -> dict[str, Any]:
    return {
        "schema_version": "catalog_offer.v1",
        "offer_id": f"off_{name}",
        "product": "hotel",
        "hotel": {
            "offer_id": f"off_{name}",
            "name": name,
            "location": {"name": "Mock City", "country_code": "AE"},
            "hotel_class": stars,
            "board_basis": "breakfast",
            "check_in": "2026-07-01",
            "check_out": "2026-07-08",
            "rooms": 1,
            "price": {
                "amount": price,
                "currency": "USD",
                "per": "total",
                "is_indicative": False,
            },
            "refundable": refundable,
        },
        "freshness": _freshness("live"),
        "provider_meta": {"provider": "mock", "provider_offer_id": f"mock-{name}"},
    }


@pytest.mark.asyncio
@respx.mock
async def test_search_flow_produces_offer_proposal(capsys: pytest.CaptureFixture[str]) -> None:
    # Canned LLM reply must parse as the extract-intent JSON delta shape so
    # the extract node produces a delta and the graph proceeds.
    extract_reply = json.dumps(
        {
            "delta": {
                "route": {
                    "value": {
                        "destination": {
                            "name": "Mock City",
                            "catalog_ref": "irix:city:42",
                        }
                    },
                    "confidence": 0.9,
                    "source": "utterance",
                }
            },
            "validation_errors": [],
            "missing_required_fields_proposed": [],
            "status_proposed": "draft",
        }
    )
    llm = MockLLMClient(model_id="mock-test", reply=extract_reply)

    # Catalog mocks.
    find_route = respx.post(f"{BASE_URL}/catalog.find_hotels_local").mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [
                    {"hotel_natural_key": "irix:hotel:101", "name": "Mock Resort"},
                    {"hotel_natural_key": "irix:hotel:102", "name": "Mock Inn"},
                ],
                "page": 1,
                "page_size": 50,
                "total": 2,
                "has_more": False,
                "freshness": _freshness("static"),
            },
        )
    )
    shortlist_route = respx.post(f"{BASE_URL}/catalog.shortlist_with_prices").mock(
        return_value=httpx.Response(
            200,
            json={
                "offers": [
                    _offer("Mock Resort", 1250.0, True, 5),
                    _offer("Mock Inn", 410.0, False, 3),
                    _offer("Mock City Hotel", 720.0, True, 4),
                ],
                "requested_count": 2,
                "returned_count": 3,
                "no_availability": [],
                "cached_hits": 0,
                "live_calls": 2,
                "freshness": _freshness("live"),
                "warnings": [],
            },
        )
    )

    settings = CatalogMcpSettings(
        url=BASE_URL,
        timeout_seconds=5.0,
        service_token="dev-service-token",
        transport="http",
        auth_token="dev-token",
        principal_id="agent-api",
    )
    mcp = HttpCatalogMcpClient(settings=settings)

    graph = build_graph(llm=llm, mcp=mcp, auth=AUTH)
    initial_state = {
        "conversation_id": "conv_test",
        "turn_id": "turn_test",
        "user_message_text": "I want a 5-star resort in Mock City for July",
        "user_message_language": "en",
        "primary_language": "en",
        "trip_intent": {"status": "draft", "missing_required_fields": []},
        "sse_events": [],
    }
    final_state = await graph.ainvoke(initial_state)

    # Both tools were called.
    assert find_route.called
    assert shortlist_route.called

    # Trip intent received the LLM-extracted route.
    intent = final_state.get("trip_intent") or {}
    assert "route" in intent

    # Candidates flowed through.
    assert final_state.get("candidate_hotel_ids") == ["irix:hotel:101", "irix:hotel:102"]

    # Offer proposal: <=5, refundable-aware ranking when must_refundable is
    # NOT set; default ranking is by price.
    proposal = final_state["offer_proposal"]
    assert proposal is not None
    offers = proposal["offers"]
    assert 1 <= len(offers) <= 5
    # Cheapest first when no preference signals fire.
    assert offers[0]["name"] == "Mock Inn"

    # SSE event sequence the widget would render.
    sse_events = final_state["sse_events"]
    types = [e["type"] for e in sse_events]
    assert "tool_call.started" in types
    assert "tool_call.completed" in types
    assert "summary.ready" in types

    # Print a tidy transcript so the harness output shows what the widget sees.
    # We capture deliberately so the captured output is available in the
    # ``-rP`` (or ``--show-capture=all``) view without polluting --quiet runs.
    print("\n--- SSE TRANSCRIPT ---")
    for evt in sse_events[:12]:
        detail = {k: v for k, v in evt.items() if k != "turn_id"}
        print(json.dumps(detail))
    print("--- END SSE TRANSCRIPT ---")
    captured = capsys.readouterr()
    assert "SSE TRANSCRIPT" in captured.out
    # Re-emit through stderr so pytest doesn't bury it on a green run.
    import sys
    sys.stderr.write(captured.out)


@pytest.mark.asyncio
@respx.mock
async def test_search_flow_falls_back_to_live_search_when_no_candidates() -> None:
    """When find_hotels_local returns 0 hits, the graph hits search_destination_live."""

    extract_reply = json.dumps(
        {
            "delta": {
                "route": {
                    "value": {
                        "destination": {
                            "name": "Unknown",
                            "catalog_ref": "irix:city:99",
                        }
                    },
                    "confidence": 0.85,
                    "source": "utterance",
                }
            },
            "validation_errors": [],
            "missing_required_fields_proposed": [],
            "status_proposed": "draft",
        }
    )
    llm = MockLLMClient(model_id="mock-test", reply=extract_reply)

    respx.post(f"{BASE_URL}/catalog.find_hotels_local").mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [],
                "page": 1,
                "page_size": 50,
                "total": 0,
                "has_more": False,
                "freshness": _freshness("static"),
            },
        )
    )
    live_route = respx.post(f"{BASE_URL}/catalog.search_destination_live").mock(
        return_value=httpx.Response(
            200,
            json={
                "run": {
                    "search_run_id": "123e4567-e89b-12d3-a456-426614174000",
                    "status": "ready",
                    "progress_percent": 100,
                },
                "partial_offers": [_offer("Live Discovery Inn", 999.0, True, 4)],
                "freshness": _freshness("live"),
            },
        )
    )

    settings = CatalogMcpSettings(
        url=BASE_URL,
        timeout_seconds=5.0,
        service_token="dev-service-token",
        transport="http",
        auth_token="dev-token",
        principal_id="agent-api",
    )
    mcp = HttpCatalogMcpClient(settings=settings)

    graph = build_graph(llm=llm, mcp=mcp, auth=AUTH)
    final_state = await graph.ainvoke(
        {
            "conversation_id": "conv_fb",
            "turn_id": "turn_fb",
            "user_message_text": "fallback me",
            "user_message_language": "en",
            "primary_language": "en",
            "trip_intent": {"status": "draft", "missing_required_fields": []},
            "sse_events": [],
        }
    )

    assert live_route.called
    proposal = final_state["offer_proposal"]
    assert proposal is not None
    assert proposal["offers"][0]["name"] == "Live Discovery Inn"
