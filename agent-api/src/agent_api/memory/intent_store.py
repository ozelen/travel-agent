"""Trip-intent persistence between conversation turns.

Two-tier storage:

* **Redis (preferred)** — survives agent-api restarts and works across
  multiple workers/replicas. Keys live under ``tour-agent:intent:<conv>``
  with a 7-day TTL.
* **In-process dict (fallback)** — used when Redis is unreachable at
  import time. Same shape, scoped to a single worker, lost on restart.

The reduced-scope demo flow uses ``get`` / ``set_`` / ``clear`` from
graph nodes. None of them are awaited because the rest of the demo
pipeline is sync; Redis access is via the synchronous client which is
fine at our request rate.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

log = logging.getLogger(__name__)

_KEY_PREFIX = "tour-agent:intent:"
_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days

_REDIS_URL = os.environ.get("AGENT_API_REDIS_URL") or os.environ.get(
    "REDIS_URL", "redis://localhost:6379/0"
)


def _make_redis() -> Any | None:
    """Try once to construct a Redis client; ``None`` if unreachable.

    We connect lazily and cache the client; a failed connect falls back
    to the in-process dict so the demo keeps working without Redis on
    laptop / unit-test environments.
    """

    try:
        import redis  # type: ignore[import-untyped]

        client = redis.Redis.from_url(_REDIS_URL, decode_responses=True)
        client.ping()
        log.info("intent_store: Redis backend (%s)", _REDIS_URL)
        return client
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "intent_store: Redis unavailable (%s) — falling back to in-process dict",
            exc,
        )
        return None


_REDIS: Any | None = _make_redis()

# In-process fallback. Single-worker only.
_STORE: dict[str, dict[str, Any]] = {}


def _key(conversation_id: str) -> str:
    return f"{_KEY_PREFIX}{conversation_id}"


def get(conversation_id: str) -> dict[str, Any]:
    """Return the current trip-intent draft (empty dict if none)."""

    if _REDIS is not None:
        try:
            raw = _REDIS.get(_key(conversation_id))
            if raw is None:
                return {}
            return json.loads(raw)
        except Exception as exc:  # noqa: BLE001
            log.warning("intent_store.get Redis read failed: %s", exc)
    return dict(_STORE.get(conversation_id, {}))


def set_(conversation_id: str, intent: dict[str, Any]) -> None:
    """Replace the trip-intent draft for the conversation."""

    if _REDIS is not None:
        try:
            _REDIS.set(_key(conversation_id), json.dumps(intent), ex=_TTL_SECONDS)
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("intent_store.set Redis write failed: %s", exc)
    _STORE[conversation_id] = dict(intent)


def clear(conversation_id: str) -> None:
    """Drop any stored intent. Called only from explicit user actions
    (e.g. the widget's "New conversation" button), NEVER automatically
    after itinerary proposal — the user may want to iterate.
    """

    if _REDIS is not None:
        try:
            _REDIS.delete(_key(conversation_id))
        except Exception as exc:  # noqa: BLE001
            log.warning("intent_store.clear Redis delete failed: %s", exc)
    _STORE.pop(conversation_id, None)


def all_for_test() -> dict[str, dict[str, Any]]:  # pragma: no cover
    """Expose the underlying dict to integration tests."""

    return dict(_STORE)
