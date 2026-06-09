"""Pricing models — PriceSnapshot and SearchCache.

PriceSnapshot is the durable record of one observed offer (hotel for now;
flights land in the same shape under a different `product`). Fields map
directly onto TA-002 `catalog.json`:
  - offer_id, price (amount+currency+per+is_indicative), freshness
    (captured_at, expires_at, source_kind), provider_meta (provider,
    provider_offer_id, raw_payload_ref).

SearchCache stores normalized request→response pairs keyed by a request
hash; expires_at drives invalidation.

Note: `raw_payload_ref` is an internal-only pointer (S3 key). MCP tool
outputs MUST omit it.
"""

from __future__ import annotations

import uuid

from django.core.validators import MinValueValidator
from django.db import models

from travel_catalog.apps.hotels.models import Hotel


class PriceSnapshot(models.Model):
    """One captured price observation tied to a catalog hotel."""

    class SourceKind(models.TextChoices):
        LIVE = "live", "Live provider call"
        CACHE = "cache", "Cache / pre-fetched"
        STATIC = "static", "Static / curated"

    class PricePer(models.TextChoices):
        TOTAL = "total", "Total"
        PER_PERSON = "per_person", "Per person"
        PER_NIGHT = "per_night", "Per night"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # TA-002 contract field names — keep verbatim.
    offer_id = models.CharField(max_length=64, db_index=True)
    product = models.CharField(max_length=16, default="hotel")

    hotel = models.ForeignKey(
        Hotel,
        on_delete=models.CASCADE,
        related_name="price_snapshots",
        null=True,
        blank=True,
    )

    # Price.
    amount = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(0)]
    )
    currency = models.CharField(max_length=3, help_text="ISO-4217.")
    price_per = models.CharField(
        max_length=16, choices=PricePer.choices, default=PricePer.TOTAL
    )
    is_indicative = models.BooleanField(
        default=False,
        help_text="True = cache-derived/estimated; UI must not present as guaranteed.",
    )

    # Freshness.
    source_kind = models.CharField(max_length=16, choices=SourceKind.choices)
    source_timestamp = models.DateTimeField(
        help_text="captured_at in TA-002 contract — when the provider returned this price."
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    loaded_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When THIS service stored the snapshot.",
    )

    # Provider linkage.
    provider = models.CharField(max_length=64)
    provider_offer_id = models.CharField(max_length=128)
    # INTERNAL-ONLY pointer to raw provider payload (e.g. S3 key). NEVER
    # surfaced via MCP. The hotels.services._provider_meta_payload helper
    # already omits this; the MCP layer also strips defensively.
    raw_payload_ref = models.CharField(max_length=300, blank=True, default="")

    # Internal-only: cost basis / margin. NEVER surfaced via MCP.
    internal_cost_amount = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )

    class Meta:
        indexes = [
            models.Index(fields=["hotel", "currency", "-loaded_at"]),
            models.Index(fields=["provider", "provider_offer_id"]),
            models.Index(fields=["offer_id"]),
            models.Index(fields=["expires_at"]),
        ]
        ordering = ("-loaded_at",)

    def __str__(self) -> str:
        return f"{self.offer_id} {self.amount} {self.currency} ({self.source_kind})"


class SearchCache(models.Model):
    """Cached normalized catalog search responses, keyed by request hash.

    Lifecycle:
      - written by service-layer search on cache miss
      - read by service-layer search on cache hit (subject to max_age_seconds)
      - invalidated when `expires_at` passes (Redis TTL also enforces this)
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_hash = models.CharField(max_length=128, unique=True, db_index=True)
    product = models.CharField(max_length=16)
    locale = models.CharField(max_length=8, default="en")
    currency = models.CharField(max_length=3, default="USD")

    normalized_request = models.JSONField()
    normalized_response = models.JSONField()

    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["product", "expires_at"]),
        ]
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.product} cache {self.request_hash[:8]}…"
