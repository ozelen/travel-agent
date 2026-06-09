"""User profile + search/trip history endpoints.

The whole surface is Redis-backed via ``agent_api.memory.user_store``.
Anonymous user creation is a POST with no body; profile updates are a
PATCH from the checkout form. Searches and trips are read-only here —
they're appended by the agent graph after each turn.

This is intentionally a thin pass-through layer; pydantic validates the
profile patch and Redis handles persistence. No service-layer logic
lives in this module.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from agent_api.memory import user_store

router = APIRouter(prefix="/users", tags=["users"])


class UserProfile(BaseModel):
    user_id: str
    is_anonymous: bool = True
    created_at: int | None = None
    updated_at: int | None = None
    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    phone: str | None = None
    date_of_birth: str | None = None       # ISO date YYYY-MM-DD
    nationality_iso: str | None = None     # ISO-3166 alpha-2
    passport_no: str | None = None


class ProfilePatch(BaseModel):
    """Fields the checkout form is allowed to set. All optional —
    submitting only the ones the user filled in is fine.
    """

    first_name: str | None = Field(default=None, min_length=1, max_length=80)
    last_name: str | None = Field(default=None, min_length=1, max_length=80)
    # We don't pull in email-validator just for this; a permissive regex
    # ensures the obvious typos get caught without an extra dependency.
    email: str | None = Field(
        default=None,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
        max_length=160,
    )
    phone: str | None = Field(default=None, min_length=4, max_length=40)
    date_of_birth: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="ISO date YYYY-MM-DD",
    )
    nationality_iso: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z]{2}$",
        description="ISO-3166 alpha-2 country code",
    )
    passport_no: str | None = Field(default=None, min_length=3, max_length=40)


class SearchEntry(BaseModel):
    intent: dict[str, Any]
    saved_at: int
    conversation_id: str | None = None


class TripEntry(BaseModel):
    itinerary: dict[str, Any]
    saved_at: int
    conversation_id: str | None = None


class SearchList(BaseModel):
    searches: list[SearchEntry]


class TripList(BaseModel):
    trips: list[TripEntry]


@router.post(
    "",
    response_model=UserProfile,
    status_code=status.HTTP_201_CREATED,
    summary="Create a fresh anonymous user.",
)
async def create_user() -> UserProfile:
    return UserProfile(**user_store.create_anonymous())


@router.get(
    "/{user_id}",
    response_model=UserProfile,
    summary="Read a user's profile.",
)
async def get_user(user_id: str) -> UserProfile:
    profile = user_store.get(user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="user not found")
    return UserProfile(**profile)


@router.patch(
    "/{user_id}",
    response_model=UserProfile,
    summary="Update profile fields (sets is_anonymous=False if any name/email).",
)
async def patch_user(user_id: str, patch: ProfilePatch) -> UserProfile:
    # exclude_unset so we only forward fields the client actually sent.
    updated = user_store.update_profile(
        user_id, patch.model_dump(exclude_unset=True, mode="json")
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="user not found")
    return UserProfile(**updated)


@router.get(
    "/{user_id}/searches",
    response_model=SearchList,
    summary="List recent searches for this user (newest first).",
)
async def get_searches(user_id: str, limit: int = 20) -> SearchList:
    if user_store.get(user_id) is None:
        raise HTTPException(status_code=404, detail="user not found")
    rows = user_store.list_searches(user_id, limit=limit)
    return SearchList(searches=[SearchEntry(**r) for r in rows])


@router.get(
    "/{user_id}/trips",
    response_model=TripList,
    summary="List proposed/confirmed trips for this user (newest first).",
)
async def get_trips(user_id: str, limit: int = 20) -> TripList:
    if user_store.get(user_id) is None:
        raise HTTPException(status_code=404, detail="user not found")
    rows = user_store.list_trips(user_id, limit=limit)
    return TripList(trips=[TripEntry(**r) for r in rows])
