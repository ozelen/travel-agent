"""initial agent_db schema

Revision ID: 0001
Revises:
Create Date: 2026-06-04 00:00:00

Hand-rolled baseline so the schema is reviewable as one diff and does
not depend on a live database for autogenerate. Mirrors
``src/agent_api/persistence/models.py`` 1:1; tables and indices match
``docs/db-schema.md``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- conversation ------------------------------------------------------
    op.create_table(
        "conversation",
        sa.Column("conversation_id", sa.String(64), primary_key=True),
        sa.Column("customer_id", sa.String(64), nullable=True),
        sa.Column("trip_intent_id", sa.String(64), nullable=True),
        sa.Column("channel", sa.String(32), nullable=False, server_default="web_widget"),
        sa.Column("primary_language", sa.String(16), nullable=False, server_default="en"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("turn_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.create_index("ix_conversation_customer_id", "conversation", ["customer_id"])

    # --- turn --------------------------------------------------------------
    op.create_table(
        "turn",
        sa.Column("turn_id", sa.String(64), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.String(64),
            sa.ForeignKey("conversation.conversation_id"),
            nullable=False,
        ),
        sa.Column("sequence_start", sa.Integer(), nullable=False),
        sa.Column("sequence_end", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(32), nullable=True),
    )
    op.create_index("ix_turn_conversation_started", "turn", ["conversation_id", "started_at"])

    # --- message_content ---------------------------------------------------
    op.create_table(
        "message_content",
        sa.Column("event_id", sa.String(64), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.String(64),
            sa.ForeignKey("conversation.conversation_id"),
            nullable=False,
        ),
        sa.Column("turn_id", sa.String(64), sa.ForeignKey("turn.turn_id"), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("language_detected", sa.String(16), nullable=True),
        sa.Column("language_normalized_to", sa.String(16), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=True),
    )
    op.create_index(
        "ix_message_content_conversation_sequence",
        "message_content",
        ["conversation_id", "sequence"],
        unique=True,
    )
    op.create_index("ix_message_content_created_at", "message_content", ["created_at"])

    # --- extracted_fact_row ------------------------------------------------
    op.create_table(
        "extracted_fact_row",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "conversation_id",
            sa.String(64),
            sa.ForeignKey("conversation.conversation_id"),
            nullable=False,
        ),
        sa.Column("turn_id", sa.String(64), sa.ForeignKey("turn.turn_id"), nullable=False),
        sa.Column("trip_intent_id", sa.String(64), nullable=True),
        sa.Column("customer_id", sa.String(64), nullable=True),
        sa.Column("path", sa.String(128), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("is_user_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("superseded_by_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_extracted_fact_conversation_path",
        "extracted_fact_row",
        ["conversation_id", "path"],
    )
    op.create_index("ix_extracted_fact_created_at", "extracted_fact_row", ["created_at"])

    # --- rolling_summary ---------------------------------------------------
    op.create_table(
        "rolling_summary",
        sa.Column("rolling_summary_id", sa.String(64), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.String(64),
            sa.ForeignKey("conversation.conversation_id"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("from_turn_id", sa.String(64), nullable=False),
        sa.Column("to_turn_id", sa.String(64), nullable=False),
        sa.Column("from_sequence", sa.Integer(), nullable=False),
        sa.Column("to_sequence", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_language", sa.String(16), nullable=False, server_default="en"),
        sa.Column("text_original_language", sa.String(16), nullable=True),
        sa.Column("open_questions", sa.JSON(), nullable=True),
        sa.Column("known_constraints", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_model", sa.String(64), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_rolling_summary_conversation_version",
        "rolling_summary",
        ["conversation_id", "version"],
        unique=True,
    )

    # --- conversation_summary ----------------------------------------------
    op.create_table(
        "conversation_summary",
        sa.Column(
            "conversation_id",
            sa.String(64),
            sa.ForeignKey("conversation.conversation_id"),
            primary_key=True,
        ),
        sa.Column("trip_intent_id", sa.String(64), nullable=True),
        sa.Column("customer_id", sa.String(64), nullable=True),
        sa.Column("recap_text", sa.Text(), nullable=False),
        sa.Column("recap_language", sa.String(16), nullable=False, server_default="en"),
        sa.Column("urgency", sa.String(16), nullable=True),
        sa.Column("sentiment", sa.String(16), nullable=True),
        sa.Column("handoff_reason", sa.String(32), nullable=True),
        sa.Column("missing_fields", sa.JSON(), nullable=True),
        sa.Column("low_confidence_fields", sa.JSON(), nullable=True),
        sa.Column("rolling_summary_version", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_model", sa.String(64), nullable=True),
    )

    # --- llm_usage_event ---------------------------------------------------
    op.create_table(
        "llm_usage_event",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("conversation_id", sa.String(64), nullable=False),
        sa.Column("turn_id", sa.String(64), nullable=False),
        sa.Column("llm_call_id", sa.String(64), nullable=False, unique=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model_id", sa.String(64), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cached_input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reasoning_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("finish_reason", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_llm_usage_conversation_created",
        "llm_usage_event",
        ["conversation_id", "created_at"],
    )
    op.create_index("ix_llm_usage_turn", "llm_usage_event", ["turn_id"])

    # --- mcp_call_event ----------------------------------------------------
    op.create_table(
        "mcp_call_event",
        sa.Column("tool_call_id", sa.String(64), primary_key=True),
        sa.Column("conversation_id", sa.String(64), nullable=False),
        sa.Column("turn_id", sa.String(64), nullable=False),
        sa.Column("audit_id", sa.String(64), nullable=False, unique=True),
        sa.Column("tool_name", sa.String(64), nullable=False),
        sa.Column("tool_version", sa.String(16), nullable=False, server_default="v1"),
        sa.Column("args_schema_ref", sa.String(128), nullable=False),
        sa.Column("result_schema_ref", sa.String(128), nullable=True),
        sa.Column("args", sa.JSON(), nullable=False),
        sa.Column("result_summary", sa.JSON(), nullable=True),
        sa.Column("result_ref", sa.String(256), nullable=True),
        sa.Column("auth", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),
    )
    op.create_index(
        "ix_mcp_call_conversation_started",
        "mcp_call_event",
        ["conversation_id", "started_at"],
    )
    op.create_index("ix_mcp_call_tool_name", "mcp_call_event", ["tool_name"])

    # --- customer_profile_snapshot -----------------------------------------
    op.create_table(
        "customer_profile_snapshot",
        sa.Column("customer_id", sa.String(64), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("snapshot_taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("redacted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_customer_profile_snapshot_taken_at",
        "customer_profile_snapshot",
        ["snapshot_taken_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_customer_profile_snapshot_taken_at", table_name="customer_profile_snapshot")
    op.drop_table("customer_profile_snapshot")

    op.drop_index("ix_mcp_call_tool_name", table_name="mcp_call_event")
    op.drop_index("ix_mcp_call_conversation_started", table_name="mcp_call_event")
    op.drop_table("mcp_call_event")

    op.drop_index("ix_llm_usage_turn", table_name="llm_usage_event")
    op.drop_index("ix_llm_usage_conversation_created", table_name="llm_usage_event")
    op.drop_table("llm_usage_event")

    op.drop_table("conversation_summary")

    op.drop_index("ix_rolling_summary_conversation_version", table_name="rolling_summary")
    op.drop_table("rolling_summary")

    op.drop_index("ix_extracted_fact_created_at", table_name="extracted_fact_row")
    op.drop_index("ix_extracted_fact_conversation_path", table_name="extracted_fact_row")
    op.drop_table("extracted_fact_row")

    op.drop_index("ix_message_content_created_at", table_name="message_content")
    op.drop_index("ix_message_content_conversation_sequence", table_name="message_content")
    op.drop_table("message_content")

    op.drop_index("ix_turn_conversation_started", table_name="turn")
    op.drop_table("turn")

    op.drop_index("ix_conversation_customer_id", table_name="conversation")
    op.drop_table("conversation")
