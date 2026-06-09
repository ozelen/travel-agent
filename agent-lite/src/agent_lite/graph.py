"""Lean Tour Agent — a single LangGraph compiled from MCP-loaded tools.

This replaces the ~2,000 LOC of ``agent-api/`` with a ReAct-style agent
whose tools are auto-discovered from the Travel Catalog MCP server.

Boot path:
- ``langgraph dev`` (or ``langgraph up`` in docker) loads this module.
- The CLI calls ``make_graph()`` which returns a compiled graph.
- The CLI exposes the LangGraph Agent-Protocol HTTP+SSE surface
  (``POST /runs/stream``, ``POST /threads``, …) — no FastAPI here.

What we still own (the product IP):
- The system prompt below (gather → search → present → book).
- The MCP server URL config.

What we drop versus ``agent-api/``:
- FastAPI app, SSE broker, /messages endpoint  → ``langgraph dev`` REST/SSE.
- Custom HTTP MCP client + pydantic mirrors + tool dispatchers → ``MultiServerMCPClient``.
- Mock/Anthropic/OpenAI client wrappers, token-usage ledger → ``init_chat_model``.
- In-process intent store → thread state checkpoints (built in).
"""

from __future__ import annotations

import os
from datetime import date

from langchain.agents import create_agent
from langchain_mcp_adapters.client import MultiServerMCPClient


_CATALOG_MCP_URL = os.environ.get(
    "CATALOG_MCP_URL", "http://travel-catalog-mcp:8002/mcp"
)
_MODEL_ID = os.environ.get("AGENT_LITE_MODEL", "openai:gpt-4o-mini")


def _system_prompt() -> str:
    """The instruction that turns ``create_agent``'s ReAct loop into the
    4-step travel-agent flow.

    Notice what's NOT in here:
    - We don't tell the LLM the tool JSON shapes — it discovers them from
      the MCP server via ``tools.list``.
    - We don't tell it the order to call tools — the model decides based
      on the conversation. The required-info checklist below is enough to
      keep it from skipping the gather step.
    """

    today = date.today().isoformat()
    return f"""You are a helpful travel agent. Today is {today}.

Your job is a 4-step flow:

1. **Gather** the trip details from the user. Required:
   - origin (city or airport)
   - destination (city or region)
   - check-in date and check-out date (YYYY-MM-DD; infer year from "today")
   - travellers (adults, children)
   - budget in USD
   Ask ONE short, friendly follow-up question for the most important
   missing piece. Do not ask for fields the user already gave you. Do not
   ask multiple questions at once.

2. **Search** in parallel once required fields are present:
   - call ``find_flights_stub`` with origin/destination/dates/travellers/budget
   - call ``find_hotels_local`` with the destination (use a city-shaped
     destination like ``{{"city": {{"natural_key": "irix:city:65"}}}}`` — the
     defaults are Istanbul=65, Antalya=48, Dubai=1067, Paris=1066, London=1065)
   - then ``shortlist_with_prices`` against the top hotel candidates
     (skip if zero candidates — fall back to the local ones with indicative
     pricing in your summary)

3. **Present** the best picks:
   - Pick the top 1 flight (cheapest within stops/refundable preferences).
   - Pick the top 1 hotel (cheapest at or above min star rating).
   - Compute the total and how it compares to the budget.

4. **Confirm and book**:
   - Show the user the chosen flight + hotel + total. Ask if they want
     to book.
   - When the user confirms ("yes", "book it", "confirm"), call
     ``emulate_booking`` with the selected flight + hotel + travellers +
     budget. Return the confirmation code in your reply.

Important guardrails:
- Never invent dates the user didn't provide.
- Never claim a real booking. ``emulate_booking`` is a demo confirmation.
- If a tool returns 0 results, tell the user and ask if they want to try
  a different destination or dates — don't loop on the same call.
"""


async def make_graph():
    """LangGraph CLI entrypoint.

    Connects to the catalog MCP server, auto-loads every tool it advertises,
    and binds them to the OpenAI model via ``create_agent``. Returns the
    compiled graph the CLI runs.
    """

    client = MultiServerMCPClient(
        {
            "travel_catalog": {
                "url": _CATALOG_MCP_URL,
                "transport": "streamable_http",
            }
        }
    )
    tools = await client.get_tools()
    return create_agent(
        _MODEL_ID,
        tools,
        system_prompt=_system_prompt(),
    )
