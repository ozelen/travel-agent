"""Provider mappings.

Provider-specific identifiers stay BEHIND adapter boundaries (per TA-002
contracts and the building-block doc). These models are the catalog-side
projection — they hold the mapping from a provider's id to our normalized
records, but never the provider's raw response shape.

A `ProviderMapping` row maps one external entity (hotel, airport, airline,
destination) to its internal `catalog_ref`. `RouteMapping` declares which
origin↔destination pairs are bookable for which provider.
"""

from __future__ import annotations

import uuid

from django.db import models


class ProviderMapping(models.Model):
    """Maps an external provider's id to one of our normalized records.

    `target_kind` says which app the `target_catalog_ref` points at; this
    keeps the table generic without forcing a polymorphic FK.
    """

    class TargetKind(models.TextChoices):
        HOTEL = "hotel", "Hotel"
        DESTINATION = "destination", "Destination"
        AIRPORT = "airport", "Airport"
        AIRLINE = "airline", "Airline"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    provider = models.CharField(
        max_length=64,
        help_text="Provider code, e.g. 'irix', 'amadeus'.",
    )
    provider_entity_id = models.CharField(max_length=128)

    target_kind = models.CharField(max_length=16, choices=TargetKind.choices)
    target_catalog_ref = models.CharField(max_length=64)

    # Free-form provider attributes useful for debugging — opaque blob,
    # never surfaced via MCP.
    provider_attrs = models.JSONField(default=dict, blank=True)

    is_active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "provider_entity_id", "target_kind"),
                name="uniq_provider_entity",
            ),
        ]
        indexes = [
            models.Index(fields=["target_kind", "target_catalog_ref"]),
            models.Index(fields=["provider", "target_kind"]),
        ]

    def __str__(self) -> str:
        return (
            f"{self.provider}:{self.target_kind}:{self.provider_entity_id} "
            f"→ {self.target_catalog_ref}"
        )


class RouteMapping(models.Model):
    """A bookable route (origin↔destination) for a provider.

    Used by flight search to filter providers that actually serve a given
    origin/destination pair.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=64)

    origin_airport_iata = models.CharField(max_length=3)
    destination_airport_iata = models.CharField(max_length=3)

    is_round_trip_supported = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "origin_airport_iata", "destination_airport_iata"),
                name="uniq_provider_route",
            ),
        ]
        indexes = [
            models.Index(fields=["origin_airport_iata", "destination_airport_iata"]),
        ]

    def __str__(self) -> str:
        return (
            f"{self.provider}: {self.origin_airport_iata}→{self.destination_airport_iata}"
        )
