"""SQLAlchemy ORM models for ``agent_db``.

These mirror the TA-002 contract families one-to-one. Field names match
the contract field names verbatim. JSON columns hold the inner shapes
that JSON Schema describes — we do not flatten ``ExtractedFact`` into
columns; the envelope is preserved end-to-end.

See ``docs/db-schema.md`` for the cross-reference table.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Declarative base for ``agent_db`` tables."""


# --- Conversation aggregate -------------------------------------------------


class ConversationORM(Base):
    """Header row for one conversation. Mirrors ``conversation.v1``."""

    __tablename__ = "conversation"

    conversation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    trip_intent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    channel: Mapped[str] = mapped_column(String(32), default="web_widget", nullable=False)
    primary_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    turn_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    turns: Mapped[list[TurnORM]] = relationship(back_populates="conversation")


# --- Turn + events ----------------------------------------------------------


class TurnORM(Base):
    """One logical user turn. Groups one or more ConversationEvents."""

    __tablename__ = "turn"

    turn_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversation.conversation_id"), nullable=False
    )
    sequence_start: Mapped[int] = mapped_column(Integer, nullable=False)
    sequence_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)

    conversation: Mapped[ConversationORM] = relationship(back_populates="turns")
    messages: Mapped[list[MessageContentORM]] = relationship(back_populates="turn")

    __table_args__ = (Index("ix_turn_conversation_started", "conversation_id", "started_at"),)


class MessageContentORM(Base):
    """Persisted ``ConversationEvent`` rows (raw text included, consent-gated)."""

    __tablename__ = "message_content"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversation.conversation_id"), nullable=False
    )
    turn_id: Mapped[str] = mapped_column(String(64), ForeignKey("turn.turn_id"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    language_detected: Mapped[str | None] = mapped_column(String(16), nullable=True)
    language_normalized_to: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metadata_: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)

    turn: Mapped[TurnORM] = relationship(back_populates="messages")

    __table_args__ = (
        Index(
            "ix_message_content_conversation_sequence",
            "conversation_id",
            "sequence",
            unique=True,
        ),
        Index("ix_message_content_created_at", "created_at"),
    )


# --- Extracted facts --------------------------------------------------------


class ExtractedFactRowORM(Base):
    """One row per extracted fact path.

    The envelope (``value``, ``confidence``, ``source``, ``provenance``,
    ``language``) is stored as JSON exactly as it appears on the wire.
    """

    __tablename__ = "extracted_fact_row"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversation.conversation_id"), nullable=False
    )
    turn_id: Mapped[str] = mapped_column(String(64), ForeignKey("turn.turn_id"), nullable=False)
    trip_intent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    path: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    is_user_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    superseded_by_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_extracted_fact_conversation_path", "conversation_id", "path"),
        Index("ix_extracted_fact_created_at", "created_at"),
    )


# --- Summaries --------------------------------------------------------------


class RollingSummaryORM(Base):
    """``rolling_summary.v1`` rows — one per version per conversation."""

    __tablename__ = "rolling_summary"

    rolling_summary_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversation.conversation_id"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    from_turn_id: Mapped[str] = mapped_column(String(64), nullable=False)
    to_turn_id: Mapped[str] = mapped_column(String(64), nullable=False)
    from_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    to_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    text_original_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    open_questions: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    known_constraints: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        Index(
            "ix_rolling_summary_conversation_version",
            "conversation_id",
            "version",
            unique=True,
        ),
    )


class ConversationSummaryORM(Base):
    """Terminal ``conversation_summary.v1`` row — one per conversation."""

    __tablename__ = "conversation_summary"

    conversation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("conversation.conversation_id"),
        primary_key=True,
    )
    trip_intent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recap_text: Mapped[str] = mapped_column(Text, nullable=False)
    recap_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    urgency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sentiment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    handoff_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    missing_fields: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    low_confidence_fields: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    rolling_summary_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_model: Mapped[str | None] = mapped_column(String(64), nullable=True)


# --- Observability ledgers --------------------------------------------------


class LlmUsageEventORM(Base):
    """``token_usage.v1`` per LLM call — cost ledger."""

    __tablename__ = "llm_usage_event"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    turn_id: Mapped[str] = mapped_column(String(64), nullable=False)
    llm_call_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model_id: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cached_input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    finish_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_llm_usage_conversation_created", "conversation_id", "created_at"),
        Index("ix_llm_usage_turn", "turn_id"),
    )


class McpCallEventORM(Base):
    """``mcp_tool_call.v1`` audit row — one per tool invocation."""

    __tablename__ = "mcp_call_event"

    tool_call_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    turn_id: Mapped[str] = mapped_column(String(64), nullable=False)
    audit_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_version: Mapped[str] = mapped_column(String(16), default="v1", nullable=False)
    args_schema_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    result_schema_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    args: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    result_ref: Mapped[str | None] = mapped_column(String(256), nullable=True)
    auth: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Numeric(12, 6), nullable=True)
    metadata_: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)

    __table_args__ = (
        Index("ix_mcp_call_conversation_started", "conversation_id", "started_at"),
        Index("ix_mcp_call_tool_name", "tool_name"),
    )


# --- Customer profile snapshot (read-mostly cache) --------------------------


class CustomerProfileSnapshotORM(Base):
    """Read-mostly cache of ``customer_profile.v1``.

    Sync direction is owned by TA-016 (whichever side is the durable
    record). Agent API reads this table for prompt context; writes here
    are debounced from the consent-gated update path.
    """

    __tablename__ = "customer_profile_snapshot"

    customer_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    snapshot_taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    redacted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (Index("ix_customer_profile_snapshot_taken_at", "snapshot_taken_at"),)
