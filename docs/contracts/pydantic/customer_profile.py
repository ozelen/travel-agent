"""DRAFT — proposal under TA-002.

Customer Profile — durable, multi-trip.

Holds long-lived, customer-owned facts: identity, persistent preferences,
loyalty memberships, accessibility/medical/dietary needs, consent state.

Naming: customer_profile.v1
Status: proposal (not adopted)
Consumers: Agent API (read on conversation start, write on user-confirmed
  updates), Travel Catalog (read-only, for personalisation hints),
  Human Agent UI.

Key rule: Trip-specific facts (this destination, these dates, this party
configuration) live in TripIntent, NOT here.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, EmailStr, Field

from extracted_fact import ExtractedFact


# --- value types ---------------------------------------------------------


class ConsentScope(str, Enum):
    STORE_PROFILE = "store_profile"
    STORE_CONVERSATION = "store_conversation"
    MARKETING = "marketing"
    SHARE_WITH_HUMAN_AGENT = "share_with_human_agent"
    LLM_PROCESSING = "llm_processing"


class ConsentRecord(BaseModel):
    scope: ConsentScope
    granted: bool
    granted_at: datetime
    expires_at: Optional[datetime] = None
    source_turn_id: Optional[str] = Field(
        default=None,
        description="Conversation turn where consent was captured.",
    )


class HotelClass(str, Enum):
    ANY = "any"
    BUDGET = "budget"
    MID = "mid"
    UPSCALE = "upscale"
    LUXURY = "luxury"


class BoardBasis(str, Enum):
    ROOM_ONLY = "room_only"
    BREAKFAST = "breakfast"
    HALF_BOARD = "half_board"
    FULL_BOARD = "full_board"
    ALL_INCLUSIVE = "all_inclusive"


class TravelPace(str, Enum):
    RELAXED = "relaxed"
    BALANCED = "balanced"
    PACKED = "packed"


class PersistentPreferences(BaseModel):
    """Stable preferences the customer expects to apply across trips."""

    preferred_languages: list[str] = Field(
        default_factory=list,
        description="BCP-47 tags, in order of preference.",
    )
    preferred_currency: Optional[str] = Field(
        default=None, description="ISO-4217 code."
    )
    preferred_hotel_class: Optional[HotelClass] = None
    preferred_board_basis: Optional[BoardBasis] = None
    preferred_airlines: list[str] = Field(default_factory=list)
    avoid_airlines: list[str] = Field(default_factory=list)
    prefers_direct_flights: Optional[bool] = None
    typical_baggage: Optional[str] = None
    preferred_seat: Optional[str] = None  # aisle/window/extra-legroom/...
    travel_pace: Optional[TravelPace] = None
    activity_interests: list[str] = Field(default_factory=list)


class AccessibilityNeed(BaseModel):
    code: str  # e.g. "wheelchair", "step_free", "service_animal"
    notes: Optional[str] = None


class DietaryNeed(BaseModel):
    code: str  # e.g. "vegan", "halal", "kosher", "gluten_free"
    notes: Optional[str] = None


class MedicalNeed(BaseModel):
    code: str  # e.g. "oxygen", "fridge_for_medication"
    notes: Optional[str] = None


class LoyaltyMembership(BaseModel):
    program: str
    tier: Optional[str] = None
    member_id_masked: Optional[str] = Field(
        default=None,
        description="Last 4 chars only by default; full id is PII and stored separately.",
    )


# --- aggregate root ------------------------------------------------------


class CustomerProfile(BaseModel):
    """Durable customer profile.

    Persistence boundary: Agent API owns writes. Travel Catalog has
    read-only access for personalisation. Conversation-derived updates
    are applied only after user confirmation (is_user_confirmed=true on
    the source ExtractedFact).
    """

    schema_version: str = Field(default="customer_profile.v1", frozen=True)

    customer_id: str = Field(description="Stable internal id (not PII).")
    external_ids: dict[str, str] = Field(
        default_factory=dict,
        description="Map of system → external id (CRM, agency CRM, etc.).",
    )

    # Identity (all PII — see open-questions on retention/redaction).
    display_name: Optional[ExtractedFact[str]] = None
    given_name: Optional[ExtractedFact[str]] = None
    family_name: Optional[ExtractedFact[str]] = None
    email: Optional[ExtractedFact[EmailStr]] = None
    phone_e164: Optional[ExtractedFact[str]] = None
    date_of_birth: Optional[ExtractedFact[date]] = None
    home_country: Optional[ExtractedFact[str]] = None  # ISO 3166-1 alpha-2
    home_city: Optional[ExtractedFact[str]] = None

    # Long-lived preferences and needs.
    preferences: Optional[ExtractedFact[PersistentPreferences]] = None
    accessibility_needs: list[ExtractedFact[AccessibilityNeed]] = Field(
        default_factory=list
    )
    dietary_needs: list[ExtractedFact[DietaryNeed]] = Field(default_factory=list)
    medical_needs: list[ExtractedFact[MedicalNeed]] = Field(default_factory=list)
    loyalty_memberships: list[ExtractedFact[LoyaltyMembership]] = Field(
        default_factory=list
    )

    # Consent and audit.
    consents: list[ConsentRecord] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    last_seen_at: Optional[datetime] = None

    # Soft-delete / deletion-on-request marker.
    redacted: bool = False
    redacted_at: Optional[datetime] = None
