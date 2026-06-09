"""Short-lived memory boundary.

Interfaces only — Redis-backed implementations are TA-016 territory.
Two interfaces live here:

* :class:`SessionStore` — per-conversation transient state (recent
  turns, idempotency keys, SSE coordination tokens).
* :class:`SummaryCache` — the latest ``rolling_summary.v1`` text for a
  conversation, primed from Postgres on first miss.
"""

from agent_api.memory.interface import (
    SessionStore,
    SummaryCache,
    get_session_store,
    get_summary_cache,
)

__all__ = [
    "SessionStore",
    "SummaryCache",
    "get_session_store",
    "get_summary_cache",
]
