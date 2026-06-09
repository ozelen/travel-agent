"""Pricing services — freshness checks and cache management."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from .models import PriceSnapshot


@dataclass(frozen=True, slots=True)
class FreshnessReport:
    """LLM-safe freshness report — internal cost/margin omitted."""

    offer_id: str
    is_fresh: bool
    captured_at: str  # ISO-8601 UTC
    expires_at: str | None
    source_kind: str
    age_seconds: int


def check_price_freshness(
    offer_id: str, *, max_age_seconds: int | None = None
) -> FreshnessReport | None:
    """Return a freshness report for the latest snapshot of an offer."""
    snapshot = (
        PriceSnapshot.objects.filter(offer_id=offer_id)
        .order_by("-loaded_at")
        .first()
    )
    if snapshot is None:
        return None

    now = datetime.now(tz=UTC)
    captured = snapshot.source_timestamp
    if captured.tzinfo is None:
        captured = captured.replace(tzinfo=UTC)
    age = int((now - captured).total_seconds())

    expired_by_ts = snapshot.expires_at is not None and snapshot.expires_at <= now
    expired_by_age = max_age_seconds is not None and age > max_age_seconds
    is_fresh = not (expired_by_ts or expired_by_age)

    return FreshnessReport(
        offer_id=snapshot.offer_id,
        is_fresh=is_fresh,
        captured_at=_iso(captured),
        expires_at=_iso(snapshot.expires_at) if snapshot.expires_at else None,
        source_kind=snapshot.source_kind,
        age_seconds=age,
    )


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat().replace("+00:00", "Z")
