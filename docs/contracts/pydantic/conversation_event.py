"""DRAFT — proposal under TA-002.

Conversation Event — per-turn record + SSE payloads.

Every turn in the conversation produces one or more events. Events drive
both persistence (Postgres) and the SSE stream to the Chat Widget.
Multilingual: raw user text is preserved verbatim; normalized fields are
language-independent.

Naming: conversation_event.v1
Status: proposal (not adopted)
Consumers: Agent API (writes), Chat Widget (consumes via SSE), Human
  Agent UI (replay), observability pipeline.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from extracted_fact import ExtractedFact, Language
from observability import TokenUsage


class Role(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"
    HUMAN_AGENT = "human_agent"


class EventType(str, Enum):
    """SSE / persisted event types."""

    TURN_STARTED = "turn_started"
    USER_MESSAGE = "user_message"
    ASSISTANT_DELTA = "assistant_delta"        # streamed token chunk
    ASSISTANT_MESSAGE = "assistant_message"    # final assembled message
    TOOL_CALL_STARTED = "tool_call_started"
    TOOL_CALL_COMPLETED = "tool_call_completed"
    FACT_EXTRACTED = "fact_extracted"
    VALIDATION_ERROR = "validation_error"
    CLARIFICATION_REQUESTED = "clarification_requested"
    SUMMARY_UPDATED = "summary_updated"
    HANDOFF_REQUESTED = "handoff_requested"
    TURN_COMPLETED = "turn_completed"
    ERROR = "error"


class MessageContent(BaseModel):
    """Wraps user/assistant message text with multilingual metadata."""

    text: str = Field(description="Canonical text in the normalized language.")
    language: Language = Field(default_factory=Language)


class ExtractedFactPayload(BaseModel):
    """Lightweight projection of an ExtractedFact for the SSE stream.
    Full envelope lives in storage; clients get path + value + confidence."""

    path: str = Field(
        description="JSON-pointer-ish path into TripIntent or CustomerProfile, "
        "e.g. 'trip_intent.budget'."
    )
    value: Any
    confidence: float
    source: str
    is_user_confirmed: bool = False


class ToolCallRef(BaseModel):
    tool_call_id: str
    tool_name: str  # e.g. "catalog.search_hotels"


class ValidationErrorPayload(BaseModel):
    field_path: str
    rejected_value: Optional[Any] = None
    reason: str  # human-readable
    code: Optional[str] = None  # machine-readable


# --- event ---------------------------------------------------------------


class ConversationEvent(BaseModel):
    """Per-turn or sub-turn event. One Conversation = ordered stream of these.

    `turn_id` groups events that belong to the same logical user turn.
    `event_id` is unique per event.
    """

    schema_version: str = Field(default="conversation_event.v1", frozen=True)

    event_id: str
    conversation_id: str
    turn_id: str
    sequence: int = Field(
        description="Monotonic per-conversation event sequence, for ordering."
    )

    role: Role
    type: EventType
    created_at: datetime

    # Payload — exactly one of these is populated based on `type`.
    message: Optional[MessageContent] = None
    fact: Optional[ExtractedFactPayload] = None
    tool_call: Optional[ToolCallRef] = None
    validation_error: Optional[ValidationErrorPayload] = None
    summary_version: Optional[int] = None
    error_message: Optional[str] = None

    # Token usage and tool latency for this event (when applicable).
    token_usage: Optional[TokenUsage] = None

    # Free-form per-event metadata (e.g. graph node name, model id).
    metadata: Optional[dict[str, Any]] = None


class Conversation(BaseModel):
    """Header / aggregate metadata for a conversation. The event stream
    lives in a separate table; this is the row that anchors it."""

    schema_version: str = Field(default="conversation.v1", frozen=True)

    conversation_id: str
    customer_id: Optional[str] = None
    trip_intent_id: Optional[str] = None

    channel: str = Field(
        default="web_widget",
        description="web_widget | mobile_web | whatsapp | telegram | agent_console",
    )
    primary_language: str = Field(
        default="en",
        description="BCP-47 tag for the primary user language detected so far.",
    )

    started_at: datetime
    last_event_at: datetime
    ended_at: Optional[datetime] = None

    # Rolling counters (denormalized for fast UI).
    turn_count: int = 0
    total_tokens: int = 0
