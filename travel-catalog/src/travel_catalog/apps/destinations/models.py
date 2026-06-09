"""Destination, Airport, Airline models.

Field naming aligns with TA-002 `catalog.json` `Location` defs:
  - country_code (ISO 3166-1 alpha-2)
  - city, region, name
  - catalog_ref (stable opaque id used in MCP outputs)
  - iata (airport code, used by FlightSegment.departure_airport)
"""

from __future__ import annotations

import uuid

from django.db import models


class Destination(models.Model):
    """A travel destination — typically city+country, optionally region/area."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    catalog_ref = models.CharField(
        max_length=64,
        unique=True,
        help_text="Stable opaque id surfaced to MCP (e.g. 'loc_antalya_lara').",
    )

    name = models.CharField(max_length=200)
    country_code = models.CharField(
        max_length=2, help_text="ISO 3166-1 alpha-2."
    )
    region = models.CharField(max_length=120, blank=True, default="")
    city = models.CharField(max_length=120, blank=True, default="")

    # Alternate names (localized) and freeform search aliases.
    alternate_names = models.JSONField(default=list, blank=True)

    # When this destination resolves to a specific airport (e.g. island).
    primary_airport_iata = models.CharField(
        max_length=3, blank=True, default=""
    )

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["country_code", "city"]),
            models.Index(fields=["catalog_ref"]),
        ]
        ordering = ("country_code", "city", "name")

    def __str__(self) -> str:
        return f"{self.name} ({self.country_code})"


class Airport(models.Model):
    """Airport reference — used by FlightSegment.departure/arrival_airport."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    iata = models.CharField(max_length=3, unique=True, db_index=True)
    icao = models.CharField(max_length=4, blank=True, default="")
    name = models.CharField(max_length=200)
    country_code = models.CharField(max_length=2)
    city = models.CharField(max_length=120, blank=True, default="")

    destination = models.ForeignKey(
        Destination,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="airports",
    )

    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("iata",)

    def __str__(self) -> str:
        return f"{self.iata} — {self.name}"


class Airline(models.Model):
    """Airline reference — IATA code = FlightSegment.carrier."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    iata = models.CharField(max_length=2, unique=True, db_index=True)
    icao = models.CharField(max_length=3, blank=True, default="")
    name = models.CharField(max_length=200)
    country_code = models.CharField(max_length=2, blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("iata",)

    def __str__(self) -> str:
        return f"{self.iata} — {self.name}"
