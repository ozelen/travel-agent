"""Anonymous-first user persistence (Redis-backed).

Storage layout:

* ``tour-agent:user:<user_id>``           → JSON profile blob
* ``tour-agent:user:<user_id>:searches``  → Redis list (LPUSH, capped)
* ``tour-agent:user:<user_id>:trips``     → Redis list (LPUSH, capped)
* ``tour-agent:conv:<conversation_id>:user`` → user_id (for reverse lookup)

The anonymous user is created the moment the widget first hits the
backend; profile fields fill in later when the user reaches checkout.
No PII is required to start a conversation.

Like ``intent_store``, this module degrades to an in-process dict when
Redis is unreachable — keeps the demo running on laptop dev without
Redis.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from typing import Any

log = logging.getLogger(__name__)

_USER_PREFIX = "tour-agent:user:"
_CONV_USER_PREFIX = "tour-agent:conv:"
_TTL_SECONDS = 30 * 24 * 60 * 60   # 30 days
_HISTORY_CAP = 50                  # how many searches/trips per user to keep

_REDIS_URL = os.environ.get("AGENT_API_REDIS_URL") or os.environ.get(
    "REDIS_URL", "redis://localhost:6379/0"
)


def _make_redis() -> Any | None:
    try:
        import redis  # type: ignore[import-untyped]

        client = redis.Redis.from_url(_REDIS_URL, decode_responses=True)
        client.ping()
        log.info("user_store: Redis backend (%s)", _REDIS_URL)
        return client
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "user_store: Redis unavailable (%s) — using in-process fallback",
            exc,
        )
        return None


_REDIS: Any | None = _make_redis()

# In-process fallback. Single-worker only.
_USER_STORE: dict[str, dict[str, Any]] = {}
_SEARCH_STORE: dict[str, list[dict[str, Any]]] = {}
_TRIP_STORE: dict[str, list[dict[str, Any]]] = {}
_CONV_USER: dict[str, str] = {}


def _user_key(user_id: str) -> str:
    return f"{_USER_PREFIX}{user_id}"


def _searches_key(user_id: str) -> str:
    return f"{_USER_PREFIX}{user_id}:searches"


def _trips_key(user_id: str) -> str:
    return f"{_USER_PREFIX}{user_id}:trips"


def _conv_user_key(conversation_id: str) -> str:
    return f"{_CONV_USER_PREFIX}{conversation_id}:user"


# --- create / read / update -----------------------------------------------


def create_anonymous() -> dict[str, Any]:
    """Mint a brand-new anonymous user. Returns the full profile blob."""

    user_id = f"usr_{uuid.uuid4().hex}"
    profile: dict[str, Any] = {
        "user_id": user_id,
        "is_anonymous": True,
        "created_at": int(time.time()),
        "updated_at": int(time.time()),
        # Profile fields — all empty until the user reaches checkout.
        "first_name": None,
        "last_name": None,
        "email": None,
        "phone": None,
        "date_of_birth": None,
        "nationality_iso": None,
        "passport_no": None,
    }
    _write_profile(user_id, profile)
    return profile


def get(user_id: str) -> dict[str, Any] | None:
    """Read a profile blob; ``None`` if it doesn't exist."""

    if _REDIS is not None:
        try:
            raw = _REDIS.get(_user_key(user_id))
            if raw is None:
                return None
            return json.loads(raw)
        except Exception as exc:  # noqa: BLE001
            log.warning("user_store.get Redis read failed: %s", exc)
    return dict(_USER_STORE[user_id]) if user_id in _USER_STORE else None


def update_profile(user_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    """Shallow-merge ``patch`` into the user's profile.

    Filters out unknown keys so the caller can't smuggle arbitrary
    metadata into the user record. Setting ``first_name`` / ``email`` /
    etc. to a non-empty value also flips ``is_anonymous`` to False.
    """

    current = get(user_id)
    if current is None:
        return None
    allowed_fields = {
        "first_name",
        "last_name",
        "email",
        "phone",
        "date_of_birth",
        "nationality_iso",
        "passport_no",
    }
    filtered = {k: v for k, v in patch.items() if k in allowed_fields}
    if not filtered:
        return current
    merged = {**current, **filtered, "updated_at": int(time.time())}
    if merged.get("first_name") or merged.get("last_name") or merged.get("email"):
        merged["is_anonymous"] = False
    _write_profile(user_id, merged)
    return merged


def _write_profile(user_id: str, profile: dict[str, Any]) -> None:
    if _REDIS is not None:
        try:
            _REDIS.set(_user_key(user_id), json.dumps(profile), ex=_TTL_SECONDS)
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("user_store._write Redis write failed: %s", exc)
    _USER_STORE[user_id] = dict(profile)


# --- conversation ↔ user linking -------------------------------------------


def attach_conversation(conversation_id: str, user_id: str) -> None:
    """Bind a conversation to a user. Idempotent."""

    if _REDIS is not None:
        try:
            _REDIS.set(_conv_user_key(conversation_id), user_id, ex=_TTL_SECONDS)
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("user_store.attach_conversation Redis failed: %s", exc)
    _CONV_USER[conversation_id] = user_id


def user_for_conversation(conversation_id: str) -> str | None:
    """Reverse-lookup: which user owns this conversation?"""

    if _REDIS is not None:
        try:
            return _REDIS.get(_conv_user_key(conversation_id))
        except Exception as exc:  # noqa: BLE001
            log.warning("user_store.user_for_conversation Redis failed: %s", exc)
    return _CONV_USER.get(conversation_id)


# --- search + trip history ------------------------------------------------


def add_search(user_id: str, search: dict[str, Any]) -> None:
    """Prepend a search snapshot to the user's history (capped)."""

    payload = {**search, "saved_at": int(time.time())}
    if _REDIS is not None:
        try:
            key = _searches_key(user_id)
            _REDIS.lpush(key, json.dumps(payload))
            _REDIS.ltrim(key, 0, _HISTORY_CAP - 1)
            _REDIS.expire(key, _TTL_SECONDS)
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("user_store.add_search Redis failed: %s", exc)
    _SEARCH_STORE.setdefault(user_id, []).insert(0, payload)
    _SEARCH_STORE[user_id] = _SEARCH_STORE[user_id][:_HISTORY_CAP]


def list_searches(user_id: str, limit: int = 20) -> list[dict[str, Any]]:
    limit = max(1, min(limit, _HISTORY_CAP))
    if _REDIS is not None:
        try:
            raws = _REDIS.lrange(_searches_key(user_id), 0, limit - 1) or []
            return [json.loads(r) for r in raws]
        except Exception as exc:  # noqa: BLE001
            log.warning("user_store.list_searches Redis failed: %s", exc)
    return list(_SEARCH_STORE.get(user_id, []))[:limit]


def add_trip(user_id: str, trip: dict[str, Any]) -> None:
    """Prepend a confirmed-trip blob to the user's trips (capped)."""

    payload = {**trip, "saved_at": int(time.time())}
    if _REDIS is not None:
        try:
            key = _trips_key(user_id)
            _REDIS.lpush(key, json.dumps(payload))
            _REDIS.ltrim(key, 0, _HISTORY_CAP - 1)
            _REDIS.expire(key, _TTL_SECONDS)
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("user_store.add_trip Redis failed: %s", exc)
    _TRIP_STORE.setdefault(user_id, []).insert(0, payload)
    _TRIP_STORE[user_id] = _TRIP_STORE[user_id][:_HISTORY_CAP]


def list_trips(user_id: str, limit: int = 20) -> list[dict[str, Any]]:
    limit = max(1, min(limit, _HISTORY_CAP))
    if _REDIS is not None:
        try:
            raws = _REDIS.lrange(_trips_key(user_id), 0, limit - 1) or []
            return [json.loads(r) for r in raws]
        except Exception as exc:  # noqa: BLE001
            log.warning("user_store.list_trips Redis failed: %s", exc)
    return list(_TRIP_STORE.get(user_id, []))[:limit]
