"""DRAFT — proposal under TA-002.

Trip Intent — per-conversation, ephemeral until confirmed.

Captures one in-flight trip request: destination, dates, party, budget,
preferences specific to this trip, constraints, urgency. Persists to
Postgres as a draft once the user has provided enough info to summarize;
remains separate from CustomerProfile.

Naming: trip_intent.v1
Status: proposal (not adopted)
Consumers: Agent API (LangGraph state), Travel Catalog (MCP search input),
  Human Agent UI (handoff payload), Summary generation.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from extracted_fact import ExtractedFact


# --- value types ---------------------------------------------------------


class TripKind(str, Enum):
    LEISURE = "leisure"
    BUSINESS = "business"
    HONEYMOON = "honeymoon"
    FAMILY = "family"
    GROUP = "group"
    OTHER = "other"


class Urgency(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Sentiment(str, Enum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"
    FRUSTRATED = "frustrated"


class TravelerAgeBand(str, Enum):
    INFANT = "infant"     # < 2
    CHILD = "child"       # 2-11
    TEEN = "teen"         # 12-17
    ADULT = "adult"       # 18-64
    SENIOR = "senior"     # 65+


class Traveler(BaseModel):
    age_band: TravelerAgeBand
    age: Optional[int] = Field(default=None, ge=0, le=120)
    notes: Optional[str] = None


class DateRange(BaseModel):
    earliest: date
    latest: date
    flexible_days: int = Field(default=0, ge=0)

    @field_validator("latest")
    @classmethod
    def _latest_after_earliest(cls, v: date, info) -> date:  # type: ignore[no-untyped-def]
        earliest = info.data.get("earliest")
        if earliest and v < earliest:
            raise ValueError("latest must be >= earliest")
        return v


class Budget(BaseModel):
    amount_min: Optional[float] = Field(default=None, ge=0)
    amount_max: Optional[float] = Field(default=None, ge=0)
    currency: str = Field(description="ISO-4217 code, e.g. USD")
    per: str = Field(
        default="total",
        description="'total' | 'per_person' | 'per_night'",
    )
    is_flexible: bool = False


class Location(BaseModel):
    """Normalized geographic reference. Resolved against catalog where
    possible; raw user text retained on the wrapping ExtractedFact."""

    name: Optional[str] = None
    country_code: Optional[str] = Field(
        default=None, description="ISO 3166-1 alpha-2"
    )
    region: Optional[str] = None
    city: Optional[str] = None
    iata: Optional[str] = Field(default=None, description="Airport IATA, if known.")
    catalog_ref: Optional[str] = Field(
        default=None,
        description="Travel Catalog node id, when resolved.",
    )


class Route(BaseModel):
    origin: Optional[Location] = None
    destination: Optional[Location] = None
    is_round_trip: bool = True


class TripPreferences(BaseModel):
    """Trip-scoped preferences. Distinct from durable profile preferences.
    These override the profile defaults for this trip only."""

    hotel_class: Optional[str] = None
    board_basis: Optional[str] = None
    direct_flights_only: Optional[bool] = None
    preferred_airlines: list[str] = Field(default_factory=list)
    activity_interests: list[str] = Field(default_factory=list)
    pace: Optional[str] = None
    location_in_destination: Optional[str] = Field(
        default=None, description="e.g. 'beachfront', 'city center'"
    )


class TripConstraints(BaseModel):
    """Hard constraints (vs. preferences). Violating any is a hard fail."""

    visa_concerns: list[str] = Field(default_factory=list)
    passport_validity_months: Optional[int] = Field(default=None, ge=0)
    accepted_payment_methods: list[str] = Field(default_factory=list)
    medical: list[str] = Field(default_factory=list)
    accessibility: list[str] = Field(default_factory=list)
    religious: list[str] = Field(default_factory=list)
    family: list[str] = Field(default_factory=list)
    must_be_refundable: Optional[bool] = None
    language_needs: list[str] = Field(default_factory=list)


class FollowUpChannel(str, Enum):
    CHAT = "chat"
    EMAIL = "email"
    PHONE = "phone"
    WHATSAPP = "whatsapp"
    TELEGRAM = "telegram"
    OTHER = "other"


# --- aggregate root ------------------------------------------------------


class TripIntentStatus(str, Enum):
    DRAFT = "draft"
    READY_FOR_SUMMARY = "ready_for_summary"
    SUMMARIZED = "summarized"
    HANDED_OFF = "handed_off"
    ABANDONED = "abandoned"


class TripIntent(BaseModel):
    """Per-conversation trip request.

    Lifecycle:
      draft → ready_for_summary (mandatory fields complete)
            → summarized (Summary generated)
            → handed_off (Human Agent took over)
            → abandoned (conversation ended without enough info).
    """

    schema_version: str = Field(default="trip_intent.v1", frozen=True)

    trip_intent_id: str
    conversation_id: str
    customer_id: Optional[str] = Field(
        default=None,
        description="Linked CustomerProfile id once customer is identified.",
    )

    kind: Optional[ExtractedFact[TripKind]] = None
    route: Optional[ExtractedFact[Route]] = None
    dates: Optional[ExtractedFact[DateRange]] = None
    travelers: list[ExtractedFact[Traveler]] = Field(default_factory=list)
    rooms: Optional[ExtractedFact[int]] = None
    budget: Optional[ExtractedFact[Budget]] = None

    preferences: Optional[ExtractedFact[TripPreferences]] = None
    constraints: Optional[ExtractedFact[TripConstraints]] = None

    urgency: Optional[ExtractedFact[Urgency]] = None
    sentiment: Optional[ExtractedFact[Sentiment]] = None
    preferred_follow_up: Optional[ExtractedFact[FollowUpChannel]] = None

    status: TripIntentStatus = TripIntentStatus.DRAFT

    # Tracking which mandatory fields are still missing (computed). The
    # final list of mandatory fields is an open question — see
    # open-questions.md.
    missing_required_fields: list[str] = Field(default_factory=list)

    created_at: datetime
    updated_at: datetime
