"""DRAFT — proposal under TA-002.

Token Usage / Observability metadata.

Lightweight, embeddable metadata structures used across ConversationEvent
and McpToolCall, plus a per-turn aggregate.

Naming: token_usage.v1, turn_observability.v1
Status: proposal (not adopted)
Consumers: Agent API (emits), observability pipeline (aggregates), Human
  Agent UI (per-conversation cost panel).

Boundary note: This package owns the schemas of token/cost metadata as
they appear ON contracts. TA-010 (Observability) owns how this data is
shipped, stored, alerted on, and aggregated.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class TokenUsage(BaseModel):
    """Per-event/per-tool token accounting.

    `cached_input_tokens` is split out because providers price cached
    prompt tokens differently. `reasoning_tokens` covers thinking/output
    reasoning where the provider reports them separately.
    """

    schema_version: str = Field(default="token_usage.v1", frozen=True)

    provider: str = Field(
        description="LLM provider, e.g. 'openai' | 'anthropic' | 'bedrock'."
    )
    model_id: str = Field(description="Provider-specific model id.")

    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)

    # Pre-computed dollar cost. Optional because pricing rules may live
    # downstream and be applied in the observability pipeline.
    cost_usd: Optional[float] = Field(default=None, ge=0)


class TurnObservability(BaseModel):
    """Per-turn aggregate. One row per logical user turn.

    Joins on conversation_id + turn_id. Built from the event stream so
    it's reconstructible if lost.
    """

    schema_version: str = Field(default="turn_observability.v1", frozen=True)

    conversation_id: str
    turn_id: str
    sequence: int

    started_at: datetime
    completed_at: Optional[datetime] = None
    latency_ms: Optional[int] = Field(default=None, ge=0)

    llm_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    failed_tool_calls: int = Field(default=0, ge=0)

    token_usage_total: TokenUsage
    cost_usd_total: Optional[float] = Field(default=None, ge=0)

    # Correlation ids for trace joins.
    trace_id: Optional[str] = None
    span_id: Optional[str] = None
