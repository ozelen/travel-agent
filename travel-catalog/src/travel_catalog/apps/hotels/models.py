"""Hotel + Room models.

Field naming mirrors TA-002 `catalog.json` `HotelOffer`:
  - name, hotel_class (1..5), board_basis, amenities, rating,
    description_short, image_urls
  - location is stored as a FK to Destination (catalog_ref surfaces externally).
Provider linkage lives in `mappings.ProviderMapping`, NOT on this model.
"""

from __future__ import annotations

import uuid

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from travel_catalog.apps.destinations.models import Destination


class Hotel(models.Model):
    """A normalized hotel record.

    Multiple provider offers (PriceSnapshot rows) point at this hotel via
    its `catalog_ref`. The MCP tool surface only ever returns `catalog_ref`
    — never the database UUID.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    catalog_ref = models.CharField(
        max_length=64,
        unique=True,
        help_text="Stable opaque id surfaced to MCP (e.g. 'hotel_lara_beach_resort').",
    )

    name = models.CharField(max_length=200)
    destination = models.ForeignKey(
        Destination,
        on_delete=models.PROTECT,
        related_name="hotels",
    )

    # Address bits — kept narrow; rich geocoding lives elsewhere.
    address = models.CharField(max_length=300, blank=True, default="")
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )

    star_rating = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="hotel_class in TA-002 contracts (1..5).",
    )
    rating = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(5)],
        help_text="Guest review average, 0..5.",
    )

    brand = models.CharField(max_length=120, blank=True, default="")
    amenities = models.JSONField(default=list, blank=True)
    description_short = models.TextField(blank=True, default="")
    image_urls = models.JSONField(default=list, blank=True)

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["catalog_ref"]),
            models.Index(fields=["destination", "is_active"]),
            models.Index(fields=["star_rating"]),
        ]
        ordering = ("name",)

    def __str__(self) -> str:
        return f"{self.name} [{self.catalog_ref}]"


class Room(models.Model):
    """A room type configurable per hotel."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hotel = models.ForeignKey(
        Hotel, on_delete=models.CASCADE, related_name="rooms"
    )

    room_type = models.CharField(
        max_length=64,
        help_text="e.g. 'standard_double', 'family_suite'.",
    )
    capacity_adults = models.PositiveSmallIntegerField(default=2)
    capacity_children = models.PositiveSmallIntegerField(default=0)
    amenities = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("hotel", "room_type"),
                name="uniq_room_type_per_hotel",
            ),
        ]
        ordering = ("hotel", "room_type")

    def __str__(self) -> str:
        return f"{self.hotel.catalog_ref}:{self.room_type}"
