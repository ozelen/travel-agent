"""Message ingestion endpoint.

Accepts a traveler message, runs one LangGraph turn in a background task,
and streams the assistant response via the SSE broker. The HTTP call
returns 202 immediately with the assigned ``turn_id``; the Chat Widget
keeps its SSE subscription on ``/conversations/{id}/stream`` open to
receive the events.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, status
from pydantic import BaseModel, Field

from agent_api.api.sse import get_broker
from agent_api.graph.demo_builder import build_demo_graph
from agent_api.graph.state import ConversationState
from agent_api.llm.interface import get_llm_client
from agent_api.mcp.interface import AuthPrincipal, get_mcp_client

router = APIRouter(prefix="/conversations/{conversation_id}/messages", tags=["messages"])
_log = logging.getLogger(__name__)


class MessageRequest(BaseModel):
    """User-authored message envelope. Mirrors persistence ``MessageContent``."""

    text: str = Field(min_length=1, max_length=8000)
    detected_language: str | None = Field(default=None, description="BCP-47 tag.")
    client_request_id: str | None = Field(
        default=None,
        description=(
            "Idempotency key from the Chat Widget. Used to dedupe retries "
            "inside the same SSE session."
        ),
    )


class MessageAccepted(BaseModel):
    """202 Accepted — subscribe to the SSE stream to receive events."""

    status: Literal["accepted"] = "accepted"
    conversation_id: str
    turn_id: str
    accepted_at: datetime


def _service_auth() -> AuthPrincipal:
    """Dev-time service principal. TA-011 will replace this with a real
    per-conversation token derived from the chat-widget session."""

    return AuthPrincipal(
        principal_kind="service",
        principal_id="agent-api",
        scopes=["catalog.read"],
    )


async def _run_turn(
    *,
    conversation_id: str,
    turn_id: str,
    user_message_text: str,
    user_message_language: str,
) -> None:
    """Run one LangGraph turn and fan events into the SSE broker.

    Uses ``graph.astream`` so events emitted by early nodes (e.g.
    ``extract_trip_intent``) reach the widget before later nodes finish.
    The graph's per-node ``sse_events`` field is append-only and
    cumulative; we publish only the suffix we have not seen yet.
    """

    broker = get_broker()
    try:
        llm = get_llm_client()
        mcp = get_mcp_client()
        graph = build_demo_graph(llm=llm, mcp=mcp, auth=_service_auth())

        initial: ConversationState = {
            "conversation_id": conversation_id,
            "turn_id": turn_id,
            "primary_language": user_message_language,
            "user_message_text": user_message_text,
            "user_message_language": user_message_language,
            "sse_events": [],
        }

        published = 0
        async for chunk in graph.astream(initial):
            # chunk is {node_name: state_delta}. Each delta carries the
            # full cumulative sse_events list (nodes use `_append_event`),
            # so we just publish the new suffix.
            for delta in chunk.values():
                events: list[dict[str, Any]] = delta.get("sse_events") or []
                if len(events) > published:
                    for evt in events[published:]:
                        await broker.publish(conversation_id, evt)
                    published = len(events)
            # Cooperative yield so the broker gets to flush between nodes.
            await asyncio.sleep(0)

    except Exception as exc:  # noqa: BLE001 — broad: always surface to SSE
        _log.exception("turn %s failed", turn_id)
        await broker.publish(
            conversation_id,
            {
                "type": "turn.error",
                "schema_version": "conversation_event.v1",
                "turn_id": turn_id,
                "error": {"category": "graph_failure", "message": str(exc)},
            },
        )
    finally:
        await broker.publish(
            conversation_id,
            {
                "type": "turn.completed",
                "schema_version": "conversation_event.v1",
                "turn_id": turn_id,
                "completed_at": datetime.now(UTC).isoformat(),
            },
        )


@router.post(
    "",
    response_model=MessageAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a traveler message; assistant response streams over SSE.",
)
async def post_message(
    conversation_id: str,
    payload: MessageRequest,
    background_tasks: BackgroundTasks,
) -> MessageAccepted:
    turn_id = f"turn_{uuid.uuid4().hex}"
    background_tasks.add_task(
        _run_turn,
        conversation_id=conversation_id,
        turn_id=turn_id,
        user_message_text=payload.text,
        user_message_language=payload.detected_language or "en",
    )
    return MessageAccepted(
        conversation_id=conversation_id,
        turn_id=turn_id,
        accepted_at=datetime.now(UTC),
    )
