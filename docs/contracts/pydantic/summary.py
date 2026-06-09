"""DRAFT — proposal under TA-002.

Summary — rolling conversation summary + final conversation summary.

Two shapes:
- RollingSummary: versioned, updated incrementally as the conversation
  progresses. Used for context compaction inside LangGraph and for the
  Human Agent UI "what happened so far" panel.
- ConversationSummary: terminal, structured JSON produced once the
  conversation is ready_for_summary or handed_off. Includes the
  human-readable recap plus structured pointers to TripIntent and
  CustomerProfile updates.

Naming: rolling_summary.v1, conversation_summary.v1
Status: proposal (not adopted)
Consumers: Agent API (writes), Human Agent UI (reads), Travel Catalog
  (read-only, summary forms the basis of any quote request).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from trip_intent import Sentiment, Urgency


class TurnRange(BaseModel):
    """Inclusive turn range covered by a summary version."""

    from_turn_id: str
    to_turn_id: str
    from_sequence: int
    to_sequence: int


class RollingSummary(BaseModel):
    """Versioned in-conversation summary."""

    schema_version: str = Field(default="rolling_summary.v1", frozen=True)

    conversation_id: str
    version: int = Field(ge=1)
    source_range: TurnRange

    text: str = Field(description="Canonical (normalized-language) summary text.")
    text_language: str = Field(default="en", description="BCP-47 tag.")
    text_original_language: Optional[str] = Field(
        default=None,
        description="If different from the user's primary language; rare.",
    )

    # Highlights that the graph wants to keep in context cheaply.
    open_questions: list[str] = Field(default_factory=list)
    known_constraints: list[str] = Field(default_factory=list)

    created_at: datetime
    created_by_model: Optional[str] = None
    token_count: Optional[int] = Field(default=None, ge=0)


class HandoffReason(str, Enum):
    READY_FOR_HUMAN = "ready_for_human"
    USER_REQUESTED = "user_requested"
    LOW_CONFIDENCE = "low_confidence"
    FRUSTRATION = "frustration"
    POLICY = "policy"
    PROVIDER_FAILURE = "provider_failure"
    OTHER = "other"


class MissingField(BaseModel):
    path: str             # e.g. "trip_intent.dates"
    reason: str           # "not_asked" | "ambiguous" | "user_skipped" | "low_confidence"
    last_asked_turn_id: Optional[str] = None


class ConversationSummary(BaseModel):
    """Final structured summary for handoff / persistence.

    Mirrors the 'structured JSON summary of each conversation' from the
    product scope. Optimized for the Human Agent UI and quote requests.
    """

    schema_version: str = Field(default="conversation_summary.v1", frozen=True)

    conversation_id: str
    trip_intent_id: Optional[str] = None
    customer_id: Optional[str] = None

    recap_text: str = Field(description="Human-readable recap.")
    recap_language: str = Field(default="en", description="BCP-47 tag.")

    urgency: Optional[Urgency] = None
    sentiment: Optional[Sentiment] = None
    handoff_reason: Optional[HandoffReason] = None

    missing_fields: list[MissingField] = Field(default_factory=list)
    low_confidence_fields: list[str] = Field(
        default_factory=list,
        description="Paths into TripIntent/CustomerProfile with confidence < threshold.",
    )

    rolling_summary_version: Optional[int] = Field(
        default=None,
        description="Version of the RollingSummary this final summary derives from.",
    )

    created_at: datetime
    created_by_model: Optional[str] = None
