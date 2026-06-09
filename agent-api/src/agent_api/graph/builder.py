"""LangGraph topology — wires the S-003 search flow.

Simplified flow for THIS turn:

    extract_trip_intent → find_hotels_local → call_catalog
        ├── if 0 candidates → search_destination_live → call_catalog → propose_offers
        └── else            → shortlist_with_prices  → call_catalog → propose_offers
        ↓
    summarize → END

Clarification: if ``low_confidence_fields`` (from extract) is non-empty
we route to the ``clarify`` node first, which emits a question and ends
the turn. Otherwise we proceed into the catalog dispatch path.

Tools are bound to nodes via partials so the graph topology stays
plain. The LLM and MCP clients are looked up at build time so unit
tests can swap them via the factory parameters.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

from langgraph.graph import END, START, StateGraph

from agent_api.graph import nodes
from agent_api.graph.state import ConversationState
from agent_api.llm.interface import LLMClient
from agent_api.mcp.interface import AuthPrincipal, CatalogMcpClient

if TYPE_CHECKING:
    from langgraph.graph.state import CompiledStateGraph

GRAPH_NODE_NAMES = (
    "extract_trip_intent",
    "clarify",
    "find_hotels_local",
    "search_destination_live",
    "shortlist_with_prices",
    "call_catalog",
    "propose_offers",
    "summarize",
)


def _has_low_confidence(state: ConversationState) -> str:
    """Edge predicate — route to clarify if extraction bailed."""

    if state.get("low_confidence_fields"):
        return "clarify"
    return "find_hotels_local"


def _has_candidates(state: ConversationState) -> str:
    """After find_hotels_local returns: decide shortlist vs live search."""

    if state.get("candidate_hotel_ids"):
        return "shortlist_with_prices"
    return "search_destination_live"


def _after_search_live(_state: ConversationState) -> str:
    """Live-search flow always proceeds to propose offers (with whatever
    ``partial_offers`` came back)."""

    return "propose_offers"


def build_graph(
    *,
    llm: LLMClient,
    mcp: CatalogMcpClient,
    auth: AuthPrincipal | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Build and compile the conversation StateGraph."""

    graph: StateGraph[Any, Any, Any, Any] = StateGraph(ConversationState)

    graph.add_node(
        "extract_trip_intent",
        partial(nodes.extract_trip_intent_node, llm=llm),
    )
    graph.add_node("clarify", nodes.clarify_node)
    graph.add_node("find_hotels_local", nodes.find_hotels_node)
    graph.add_node(
        "search_destination_live", nodes.search_destination_live_node
    )
    graph.add_node("shortlist_with_prices", nodes.shortlist_node)
    graph.add_node(
        "call_catalog",
        partial(nodes.call_catalog_node, mcp=mcp, auth=auth),
    )
    graph.add_node("propose_offers", nodes.propose_offers_node)
    graph.add_node("summarize", nodes.summarize_node)

    graph.add_edge(START, "extract_trip_intent")
    graph.add_conditional_edges(
        "extract_trip_intent",
        _has_low_confidence,
        {"clarify": "clarify", "find_hotels_local": "find_hotels_local"},
    )
    graph.add_edge("clarify", END)

    # find_hotels_local emits a request; call_catalog dispatches it.
    graph.add_edge("find_hotels_local", "call_catalog_find")
    graph.add_node(
        "call_catalog_find",
        partial(nodes.call_catalog_node, mcp=mcp, auth=auth),
    )
    graph.add_conditional_edges(
        "call_catalog_find",
        _has_candidates,
        {
            "shortlist_with_prices": "shortlist_with_prices",
            "search_destination_live": "search_destination_live",
        },
    )

    # Shortlist path.
    graph.add_node(
        "call_catalog_shortlist",
        partial(nodes.call_catalog_node, mcp=mcp, auth=auth),
    )
    graph.add_edge("shortlist_with_prices", "call_catalog_shortlist")
    graph.add_edge("call_catalog_shortlist", "propose_offers")

    # Live-search → propose offers directly (the live response includes
    # ``partial_offers``).
    graph.add_node(
        "call_catalog_live",
        partial(nodes.call_catalog_node, mcp=mcp, auth=auth),
    )
    graph.add_edge("search_destination_live", "call_catalog_live")
    graph.add_edge("call_catalog_live", "propose_offers")

    graph.add_edge("propose_offers", "summarize")
    graph.add_edge("summarize", END)

    return graph.compile()


__all__ = ["GRAPH_NODE_NAMES", "build_graph"]
