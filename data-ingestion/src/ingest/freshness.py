"""Freshness stamping helpers.

Every record loaded into the catalog carries:

* ``source`` — provider name (``"irix"``).
* ``source_timestamp`` — when the provider produced the value.
* ``loaded_at`` — when ingestion wrote it.
* ``expires_at`` — when downstream consumers should treat it as stale.

Helpers here keep the semantics consistent across loaders so we can adjust
freshness windows from one place when policy changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ingest.settings import get_settings


@dataclass(frozen=True, slots=True)
class FreshnessStamp:
    """Freshness metadata attached to every loaded record."""

    source: str
    source_timestamp: datetime
    loaded_at: datetime
    expires_at: datetime

    def to_payload(self) -> dict[str, str]:
        """JSON-ready representation for loaders that store this as JSONB."""

        return {
            "source": self.source,
            "source_timestamp": self.source_timestamp.isoformat(),
            "loaded_at": self.loaded_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
        }


def stamp(
    *,
    source: str,
    source_timestamp: datetime | None = None,
    ttl_seconds: int | None = None,
    now: datetime | None = None,
) -> FreshnessStamp:
    """Build a freshness stamp, defaulting to ``now`` and the service TTL."""

    settings = get_settings()
    loaded_at = now or datetime.now(tz=UTC)
    src_ts = source_timestamp or loaded_at
    ttl = ttl_seconds if ttl_seconds is not None else settings.default_freshness_ttl_seconds
    return FreshnessStamp(
        source=source,
        source_timestamp=src_ts,
        loaded_at=loaded_at,
        expires_at=loaded_at + timedelta(seconds=ttl),
    )
