"""Server-Sent Events stream for a conversation.

Emits ``conversation_event.v1``-flavoured JSON payloads (per TA-002)
plus the S-003 fine-grained per-node event types the chat widget
classifies:

- ``assistant.streaming.start`` — node about to emit
- ``assistant.token`` — single token (when LLM streams)
- ``tool_call.started`` — MCP tool dispatched (carry ``tool_name`` only)
- ``tool_call.completed`` — tool returned (``result_summary`` like
  "3 offers found")
- ``assistant.streaming.end`` — node done
- ``summary.ready`` — when the summarize node completes

A toy in-process pub/sub (:class:`SSEBroker`) carries events from
graph nodes to the SSE iterator. The production wiring substitutes
Redis pub/sub; here the in-memory broker keeps the wave-2 docker
compose self-contained and lets the integration test assert on the
exact event sequence the widget would receive.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request
from sse_starlette.sse import EventSourceResponse

router = APIRouter(prefix="/conversations/{conversation_id}", tags=["sse"])


def _heartbeat_event(conversation_id: str) -> dict[str, object]:
    """Heartbeat payload — wire-compatible with ``conversation_event.v1``."""

    return {
        "schema_version": "conversation_event.v1",
        "event_id": f"evt_{uuid.uuid4().hex}",
        "conversation_id": conversation_id,
        "turn_id": "heartbeat",
        "sequence": 0,
        "role": "system",
        "type": "turn_started",  # placeholder; real stream uses real events
        "created_at": datetime.now(UTC).isoformat(),
        "metadata": {"heartbeat": True},
    }


# ---------------------------------------------------------------------------
# In-process broker
# ---------------------------------------------------------------------------


class SSEBroker:
    """In-memory fan-out for per-conversation event streams.

    One async queue per ``conversation_id``. ``publish`` is non-blocking
    (best-effort drop on slow consumer). Replaced by Redis pub/sub in
    production — kept here so tests don't need Redis to assert event
    sequences.
    """

    def __init__(self) -> None:
        self._channels: dict[str, asyncio.Queue[dict[str, Any]]] = {}

    def get_queue(self, conversation_id: str) -> asyncio.Queue[dict[str, Any]]:
        q = self._channels.get(conversation_id)
        if q is None:
            q = asyncio.Queue(maxsize=1024)
            self._channels[conversation_id] = q
        return q

    async def publish(self, conversation_id: str, event: dict[str, Any]) -> None:
        q = self.get_queue(conversation_id)
        with contextlib.suppress(asyncio.QueueFull):
            q.put_nowait(event)

    async def publish_many(
        self, conversation_id: str, events: list[dict[str, Any]]
    ) -> None:
        for event in events:
            await self.publish(conversation_id, event)


_BROKER: SSEBroker | None = None


def get_broker() -> SSEBroker:
    """Module-level singleton broker — process-wide in-memory pub/sub."""

    global _BROKER  # noqa: PLW0603 - singleton initialization is intentional
    if _BROKER is None:
        _BROKER = SSEBroker()
    return _BROKER


# ---------------------------------------------------------------------------
# Event iterator
# ---------------------------------------------------------------------------


def _wrap_event(
    conversation_id: str, raw: dict[str, Any], sequence: int
) -> dict[str, Any]:
    """Wrap a node-emitted event into the SSE ``data:`` envelope.

    Emitted as a default-type ("message") SSE event — the browser's
    EventSource dispatches NAMED events ("assistant.message" etc.) to
    listeners on those names, but the widget only listens on "message".
    The canonical conversation_event.v1 ``type`` field on the data
    payload carries the fine-grained name the widget renders.
    """

    event_type = raw.get("type", "assistant_message")
    canonical_type = _conversation_event_type(event_type)
    # Lift any node-supplied ``metadata`` dict up so we don't end up with
    # ``metadata.metadata.text`` — and drop our wrapper-internal keys.
    inner_metadata = dict(raw.get("metadata") or {})
    for k, v in raw.items():
        if k in {"type", "turn_id", "metadata", "schema_version"}:
            continue
        inner_metadata.setdefault(k, v)

    # Widget-facing top-level fields per ``ConversationEvent`` (TA-002):
    # - text-bearing events (assistant_delta / assistant_message) carry
    #   the text under ``event.message.text``, NOT under ``metadata``.
    # - tool-call events carry the tool reference under ``event.tool_call``.
    payload: dict[str, Any] = {
        "schema_version": "conversation_event.v1",
        "event_id": f"evt_{uuid.uuid4().hex}",
        "conversation_id": conversation_id,
        "turn_id": raw.get("turn_id", "unknown"),
        "sequence": sequence,
        "role": _role_for(event_type),
        "type": canonical_type,
        "created_at": datetime.now(UTC).isoformat(),
        "metadata": inner_metadata,
    }
    if canonical_type in {"assistant_delta", "assistant_message"}:
        text = inner_metadata.get("text", "")
        if text:
            payload["message"] = {"text": text}
    elif canonical_type in {"tool_call_started", "tool_call_completed"}:
        tool_name = inner_metadata.get("tool_name") or "catalog.tool"
        # Generic label only — the widget MUST NOT see the real tool name.
        payload["tool_call"] = {
            "id": inner_metadata.get("tool_call_id", ""),
            "name": tool_name,
        }
    return {"id": f"evt_{uuid.uuid4().hex}", "data": json.dumps(payload)}


def _role_for(event_type: str) -> str:
    if event_type.startswith("tool_call"):
        return "tool"
    if event_type.startswith("assistant"):
        return "assistant"
    if event_type == "summary.ready":
        return "system"
    return "system"


def _conversation_event_type(event_type: str) -> str:
    """Map S-003 fine-grained types onto the canonical TA-002 enum."""

    mapping = {
        "assistant.streaming.start": "turn_started",
        "assistant.streaming.end": "assistant_message",
        "assistant.message": "assistant_message",  # final node-emitted text
        "assistant.token": "assistant_delta",
        "tool_call.started": "tool_call_started",
        "tool_call.completed": "tool_call_completed",
        "summary.ready": "summary_updated",
        "turn.completed": "turn_completed",
        "turn.error": "validation_error",
        # Side panel + options-card events. Use distinct canonical names
        # so the widget can dispatch them to dedicated handlers instead
        # of falling through to the generic assistant flow.
        "intent.updated": "intent_updated",
        "options.proposed": "options_proposed",
        "itinerary.proposed": "itinerary_proposed",
        "checkout.available": "checkout_available",
        "shortlist.ready": "summary_updated",
    }
    return mapping.get(event_type, "assistant_delta")


async def _event_iter(
    conversation_id: str, request: Request
) -> AsyncIterator[dict[str, str]]:
    """Yields events as they arrive on the broker; closes on client disconnect.

    Always opens with a heartbeat so proxies don't idle the connection,
    then drains the queue with a 15-second timeout that doubles as a
    heartbeat refresh.
    """

    broker = get_broker()
    queue = broker.get_queue(conversation_id)
    sequence = 0
    yield {
        "event": "heartbeat",
        "data": json.dumps(_heartbeat_event(conversation_id)),
    }
    while True:
        if await request.is_disconnected():
            return
        try:
            event = await asyncio.wait_for(queue.get(), timeout=15.0)
        except TimeoutError:
            yield {
                "event": "heartbeat",
                "data": json.dumps(_heartbeat_event(conversation_id)),
            }
            continue
        sequence += 1
        yield _wrap_event(conversation_id, event, sequence)
        if event.get("type") == "summary.ready":
            # End of turn — close the stream so the widget knows to stop.
            return


@router.get(
    "/stream",
    summary="Subscribe to conversation events (SSE).",
)
async def stream(conversation_id: str, request: Request) -> EventSourceResponse:
    return EventSourceResponse(_event_iter(conversation_id, request))


__all__ = [
    "SSEBroker",
    "get_broker",
    "router",
]
