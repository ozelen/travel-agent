"""Memory interfaces — no implementations live in this file.

The TA-016 work item owns Redis wiring and TTLs. This module exists so
graph nodes and routers can ``Depends`` on a typed boundary today.
"""

from __future__ import annotations

from typing import Protocol

from agent_api.graph.state import RecentTurnWindow, SummaryHandle


class SessionStore(Protocol):
    """Per-conversation transient state (Redis-backed in production)."""

    async def get_recent_window(self, conversation_id: str) -> RecentTurnWindow | None: ...

    async def set_recent_window(self, conversation_id: str, window: RecentTurnWindow) -> None: ...

    async def claim_idempotency_key(
        self, conversation_id: str, key: str, *, ttl_seconds: int = 300
    ) -> bool:
        """Return ``True`` if the key was newly claimed (i.e. not a retry)."""
        ...


class SummaryCache(Protocol):
    """Latest rolling-summary handle for a conversation."""

    async def get(self, conversation_id: str) -> SummaryHandle | None: ...

    async def set(self, conversation_id: str, handle: SummaryHandle) -> None: ...


def get_session_store() -> SessionStore:
    """TA-016 owner — returns a no-op stub for now."""

    raise NotImplementedError("SessionStore wiring lands in TA-016.")


def get_summary_cache() -> SummaryCache:
    """TA-016 owner — returns a no-op stub for now."""

    raise NotImplementedError("SummaryCache wiring lands in TA-016.")
