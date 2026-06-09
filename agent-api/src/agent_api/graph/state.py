"""LangGraph conversation state — typed shape only.

Why a TypedDict instead of a Pydantic model? LangGraph's reducer
machinery wants plain dicts; we get Pydantic validation at the API
boundary and at extraction time. The shape here mirrors TA-002 contract
field names exactly — see ``docs/state.md`` for the rationale.

This module intentionally does NOT import the contract Pydantic modules
to avoid coupling the graph to the proposed-package layout (TA-002 still
lives in ``docs/contracts/``). Field names are duplicated as type
aliases instead — the JSON Schema is the contract.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, TypedDict

# --- Sub-shapes -------------------------------------------------------------


class TripIntentDraft(TypedDict, total=False):
    """In-flight ``trip_intent.v1`` while the conversation runs.

    Fields are all optional because they get filled in as the user reveals
    information. The terminal write to Postgres validates against the
    full contract (TA-016 owner).
    """

    trip_intent_id: str
    status: Literal["draft", "ready_for_summary", "summarized", "handed_off", "abandoned"]
    kind: dict[str, Any]
    route: dict[str, Any]
    dates: dict[str, Any]
    travelers: list[dict[str, Any]]
    rooms: dict[str, Any]
    budget: dict[str, Any]
    preferences: dict[str, Any]
    constraints: dict[str, Any]
    urgency: dict[str, Any]
    sentiment: dict[str, Any]
    preferred_follow_up: dict[str, Any]
    missing_required_fields: list[str]


class RecentTurnWindow(TypedDict):
    """Bounded recent-message window the LLM sees verbatim.

    Anything older than the window is replaced by the rolling summary
    (``SummaryHandle``). Sizing rule lives in
    ``AGENT_API_ROLLING_SUMMARY_TRIGGER_TOKENS``.
    """

    turns: list[TurnSnapshot]
    token_count: int


class TurnSnapshot(TypedDict):
    """One turn as the LLM sees it inside the recent-window."""

    turn_id: str
    sequence: int
    role: Literal["user", "assistant", "system", "tool"]
    text: str
    language: str


class SummaryHandle(TypedDict, total=False):
    """Pointer to the latest ``rolling_summary.v1`` for this conversation.

    The summary text itself lives in Postgres (``rolling_summary`` table)
    and is loaded on demand; the handle is the cache key.
    """

    version: int
    rolling_summary_id: str
    last_covered_sequence: int
    text_token_count: int


class ToolCallLedgerEntry(TypedDict):
    """One MCP tool invocation as recorded in the per-turn ledger.

    Mirrors ``mcp_tool_call.v1`` (only the fields the graph needs to make
    routing decisions live here; the full audit row lands in Postgres).
    """

    tool_call_id: str
    tool_name: str
    status: Literal["pending", "succeeded", "failed", "timed_out", "denied"]
    started_at: datetime
    completed_at: datetime | None
    error_category: str | None
    result_count: int | None


class TokenBudgetCounters(TypedDict):
    """Running token totals enforced by the budget guard nodes.

    Compared against ``AGENT_API_TOKEN_BUDGET_PER_TURN`` and
    ``AGENT_API_TOKEN_BUDGET_PER_CONVERSATION`` from settings.
    """

    turn_input_tokens: int
    turn_output_tokens: int
    conversation_input_tokens: int
    conversation_output_tokens: int
    conversation_cost_usd: float


# --- Root state -------------------------------------------------------------


class ToolCallRequest(TypedDict, total=False):
    """One MCP tool call the LLM (or runtime) wants dispatched.

    Populated by :func:`extract_trip_intent_node` /
    :func:`find_hotels_node` and consumed by :func:`call_catalog_node`.
    ``args`` is the typed input model dumped to a JSON-compatible dict.
    """

    tool_call_id: str
    tool_name: str
    args: dict[str, Any]


class ConversationState(TypedDict, total=False):
    """Root LangGraph state for one turn.

    Fields are populated by the graph nodes in order; an aborted turn
    leaves partial state which is reconciled by the persistence node at
    the end. See ``docs/state.md`` for the full node diagram.
    """

    # Identity (set at turn start, never mutated).
    conversation_id: str
    turn_id: str
    customer_id: str | None
    primary_language: str

    # Inputs.
    user_message_text: str
    user_message_language: str

    # Working memory.
    trip_intent: TripIntentDraft
    recent_turns: RecentTurnWindow
    summary: SummaryHandle

    # Audit + budget.
    tool_calls: list[ToolCallLedgerEntry]
    token_budget: TokenBudgetCounters

    # MCP dispatch (S-003 — wired in graph/nodes.py).
    tool_call_request: ToolCallRequest | None
    tool_call_results: dict[str, dict[str, Any]]
    inflight_tool_calls: dict[str, ToolCallLedgerEntry]
    candidate_hotel_ids: list[str]
    search_run_id: str | None
    offer_proposal: dict[str, Any] | None
    low_confidence_fields: list[str]

    # Outputs (emitted as ConversationEvents).
    assistant_message_text: str
    assistant_message_language: str
    clarification_question: str | None
    handoff_reason: str | None
    error: str | None
    sse_events: list[dict[str, Any]]

    # Demo flow (reduced-scope agent — see graph/demo_builder.py).
    ready_to_search: bool
    flight_options: list[dict[str, Any]]
    hotel_offers: list[dict[str, Any]]
    ranked_flights: list[dict[str, Any]]
    ranked_hotels: list[dict[str, Any]]
    itinerary: dict[str, Any] | None
