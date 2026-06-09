"""DRAFT — proposal under TA-002.

Extracted Fact envelope. Wraps every field extracted from a user utterance
or inferred by the agent so we can carry confidence and provenance through
the pipeline (Agent API → storage → human handoff).

Naming: extracted_fact.v1
Status: proposal (not adopted)
Consumers: Agent API (LangGraph extraction nodes), Travel Catalog (only
  reads value, ignores envelope unless flagged), Human Agent UI.

DO NOT import this file from service code yet — this is a design sketch.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Generic, Optional, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class FactSource(str, Enum):
    """Where did this fact come from."""

    UTTERANCE = "utterance"          # explicit in user text
    INFERRED = "inferred"            # LLM inferred from context
    CATALOG = "catalog"              # came from Travel Catalog MCP
    PROVIDER = "provider"            # came from external travel provider (via Catalog)
    AGENT = "agent"                  # human agent edited / supplied
    SYSTEM_DEFAULT = "system_default"  # pre-configured default


class Provenance(BaseModel):
    """Pointer back to the conversation/tool event that produced the fact."""

    conversation_id: str
    turn_id: Optional[str] = Field(
        default=None,
        description="Conversation turn that produced this fact, if applicable.",
    )
    tool_call_id: Optional[str] = Field(
        default=None,
        description="MCP tool call id, if the fact was produced by a tool call.",
    )
    summary_version: Optional[int] = Field(
        default=None,
        description="If extracted from a rolling summary, the summary version.",
    )
    extractor: Optional[str] = Field(
        default=None,
        description="Name/version of the extractor (e.g. 'langgraph.extract.v3').",
    )
    captured_at: datetime


class Language(BaseModel):
    """Multilingual metadata for a fact or piece of text.

    Internal fields are normalized to a single canonical language (en by
    default for slot values). The original user wording is preserved so
    we can re-render to the user's language and audit translations.
    """

    detected: Optional[str] = Field(
        default=None,
        description="BCP-47 tag detected for the source utterance, e.g. 'es-MX'.",
    )
    normalized_to: str = Field(
        default="en",
        description="BCP-47 tag for the canonical/normalized representation.",
    )
    original_text: Optional[str] = Field(
        default=None,
        description="Verbatim source span, in the user's language.",
    )


class ExtractedFact(BaseModel, Generic[T]):
    """Envelope around any extracted slot value.

    Usage: ExtractedFact[BudgetValue], ExtractedFact[list[Traveler]], etc.
    """

    value: T
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="Extractor confidence in [0,1]. 1.0 = explicit + unambiguous.",
    )
    source: FactSource
    provenance: Provenance
    language: Language = Field(default_factory=Language)
    is_user_confirmed: bool = Field(
        default=False,
        description="True once the user has explicitly confirmed this fact.",
    )
    superseded_by: Optional[str] = Field(
        default=None,
        description="Turn id that replaced this fact, if any (for audit).",
    )
    notes: Optional[str] = None

    # Free-form provider-specific debug info. NEVER expose raw provider
    # payloads here — keep those behind provider adapters in Catalog.
    extras: Optional[dict[str, Any]] = None
