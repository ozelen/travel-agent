"""Reduced-scope demo graph for the 4-step agent flow:

    gather_intent
      ├── (gaps)         → END   (assistant asks a clarifying question)
      └── (ready_to_search)
          ├── find_flights ─┐
          ├── find_stays  ──┤   (parallel)
          │                 ↓
          │            rank_and_propose
          │                 ↓
          └──→  compose_itinerary  ──→ END

Multi-turn intent persistence is in :mod:`agent_api.memory.intent_store`.
"""

from __future__ import annotations

from functools import partial
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from agent_api.graph import demo_nodes
from agent_api.graph.state import ConversationState
from agent_api.llm.interface import LLMClient
from agent_api.mcp.interface import AuthPrincipal, CatalogMcpClient


def _route_after_gather(state: ConversationState) -> str:
    """End the turn early if the gatherer asked a clarifying question."""

    if state.get("ready_to_search"):
        return "find_flights"
    return END


def build_demo_graph(
    *,
    llm: LLMClient,
    mcp: CatalogMcpClient,
    auth: AuthPrincipal,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Build the reduced-scope conversation graph."""

    graph: StateGraph[Any, Any, Any, Any] = StateGraph(ConversationState)

    graph.add_node("gather_intent", partial(demo_nodes.gather_intent_node, llm=llm))
    graph.add_node("find_flights", demo_nodes.find_flights_node)
    graph.add_node("find_stays", partial(demo_nodes.find_stays_node, mcp=mcp, auth=auth))
    graph.add_node("rank_and_propose", demo_nodes.rank_and_propose_node)
    graph.add_node(
        "compose_itinerary", partial(demo_nodes.compose_itinerary_node, llm=llm)
    )

    graph.add_edge(START, "gather_intent")
    graph.add_conditional_edges(
        "gather_intent",
        _route_after_gather,
        {"find_flights": "find_flights", END: END},
    )
    # Both search nodes feed the ranker; they run as sequential edges in
    # LangGraph (parallel branches require a barrier sync via Send / fan-in
    # which adds complexity not justified for the demo).
    graph.add_edge("find_flights", "find_stays")
    graph.add_edge("find_stays", "rank_and_propose")
    graph.add_edge("rank_and_propose", "compose_itinerary")
    graph.add_edge("compose_itinerary", END)

    return graph.compile()
