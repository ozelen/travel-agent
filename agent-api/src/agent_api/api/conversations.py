"""Conversation lifecycle endpoints.

Creates and reads conversation aggregates. The persistence layer is
stubbed; this router demonstrates the wire shape per TA-002 (see
``docs/contracts/json-schema/conversation_event.json#Conversation``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, status
from pydantic import BaseModel

from agent_api.memory import user_store

router = APIRouter(prefix="/conversations", tags=["conversations"])


class ConversationCreateRequest(BaseModel):
    customer_id: str | None = None
    user_id: str | None = None       # bind this conversation to an existing user
    channel: str = "web_widget"
    primary_language: str = "en"
    locale: str | None = None


class ConversationResponse(BaseModel):
    """Mirrors the ``Conversation`` aggregate from TA-002."""

    schema_version: Literal["conversation.v1"] = "conversation.v1"
    conversation_id: str
    customer_id: str | None = None
    trip_intent_id: str | None = None
    channel: str = "web_widget"
    primary_language: str = "en"
    started_at: datetime
    last_event_at: datetime
    ended_at: datetime | None = None
    turn_count: int = 0
    total_tokens: int = 0


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new conversation aggregate.",
)
async def create_conversation(
    payload: ConversationCreateRequest,
) -> ConversationResponse:
    now = datetime.now(UTC)
    conversation_id = f"conv_{uuid.uuid4().hex}"

    # Bind to a user. If the client passed one we trust it (the widget
    # ensures the user exists before sending). If it didn't, we mint an
    # anonymous one so the agent always has somewhere to attribute the
    # search history.
    user_id = payload.user_id
    if not user_id or user_store.get(user_id) is None:
        user_id = user_store.create_anonymous()["user_id"]
    user_store.attach_conversation(conversation_id, user_id)

    return ConversationResponse(
        conversation_id=conversation_id,
        customer_id=payload.customer_id or user_id,
        channel=payload.channel,
        primary_language=payload.primary_language,
        started_at=now,
        last_event_at=now,
    )


@router.get(
    "/{conversation_id}",
    response_model=ConversationResponse,
    summary="Read a conversation header by id.",
)
async def get_conversation(conversation_id: str) -> ConversationResponse:
    # NOTE: stubbed. Real implementation reads from `conversation` table.
    now = datetime.now(UTC)
    return ConversationResponse(
        conversation_id=conversation_id,
        started_at=now,
        last_event_at=now,
    )
