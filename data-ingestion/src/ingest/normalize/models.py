"""Normalized payload shapes consumed by loaders.

These intentionally subset the TA-002 catalog contracts:

* Loaders write the *reference* catalog tables (countries, cities,
  locations, regions, airlines, nationalities, languages, hotels).
* The full ``CatalogOffer`` surface (live search responses) is built by
  Travel Catalog at request time — those tables are populated by the
  Catalog MCP layer, not ingestion.

Provider-shaped fields stay inside the adapter package; everything that
crosses into ``ingest.loaders`` MUST be one of these models.

The natural-key convention is:

* Reference data with a stable global identifier — ``iso:<code>`` for
  countries / nationalities, ``iata:<code>`` for airlines / airports,
  ``lang:<code>`` for languages. These are provider-agnostic so the
  loader can dedupe across providers later.
* Everything else — ``(provider, provider_id)`` carried as
  ``"<provider>:<concern>:<id>"``.

Cross-references between concerns carry ``*_natural_key`` so loaders can
enforce FK ordering (see ``docs/adapter-contract.md``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class ProviderMeta(BaseModel):
    """Pointer back to the raw provider record.

    ``provider_url`` keeps the HAL `_links.self.href` so we can refetch
    the row directly without rebuilding the path. Opaque outside
    ingestion.
    """

    provider: str
    provider_id: str = Field(
        description="Provider-side natural identifier (e.g. IRIX numeric id, IATA code)."
    )
    provider_url: str | None = Field(
        default=None,
        description="Direct fetch URL (HAL self link) if the provider returned one.",
    )
    raw_payload_ref: str | None = Field(
        default=None,
        description="Optional storage ref (S3 key) for the raw payload — not the payload.",
    )


class FreshnessPayload(BaseModel):
    """JSON-ready freshness shape — produced by :mod:`ingest.freshness`."""

    source: str
    source_timestamp: datetime
    loaded_at: datetime
    expires_at: datetime


class NormalizedBase(BaseModel):
    """Common header attached to every normalized record."""

    natural_key: str = Field(description="Stable cross-provider key used for idempotent upserts.")
    provider_meta: ProviderMeta
    freshness: FreshnessPayload


# --- reference data -------------------------------------------------------


class NormalizedCountry(NormalizedBase):
    record_kind: Literal["country"] = "country"

    iso: str = Field(min_length=2, max_length=2, description="ISO 3166-1 alpha-2.")
    name: str
    services: list[str] = Field(default_factory=list)


class NormalizedNationality(NormalizedBase):
    record_kind: Literal["nationality"] = "nationality"

    iso: str = Field(min_length=2, max_length=2, description="ISO 3166-1 alpha-2.")
    name: str


class NormalizedLanguage(NormalizedBase):
    record_kind: Literal["language"] = "language"

    code: str = Field(description="IETF-like language tag (e.g. en_GB).")
    name: str


# --- geo concerns ---------------------------------------------------------


class NormalizedCity(NormalizedBase):
    record_kind: Literal["city"] = "city"

    name: str
    code: str | None = None
    country_natural_key: str = Field(
        description="FK → NormalizedCountry.natural_key — loader validates ordering."
    )
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    services: list[str] = Field(default_factory=list)


class NormalizedLocation(NormalizedBase):
    """Sub-city point — airport, train station, port, etc."""

    record_kind: Literal["location"] = "location"

    name: str
    code: str | None = None
    type: str | None = None
    city_natural_key: str | None = Field(
        default=None,
        description="FK → NormalizedCity.natural_key when the provider supplies cityId.",
    )
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    search_area_km: float | None = Field(default=None, ge=0)
    services: list[str] = Field(default_factory=list)


class NormalizedRegion(NormalizedBase):
    record_kind: Literal["region"] = "region"

    name: str
    country_natural_key: str | None = None


# --- transport / hotels ---------------------------------------------------


class NormalizedAirline(NormalizedBase):
    record_kind: Literal["airline"] = "airline"

    iata: str = Field(min_length=2, max_length=3)
    name: str
    logo_url: str | None = None


class NormalizedHotel(NormalizedBase):
    record_kind: Literal["hotel"] = "hotel"

    name: str
    country_natural_key: str | None = None
    city_natural_key: str | None = None
    address: str | None = None
    telephone: str | None = None
    email: str | None = None
    fax: str | None = None
    zip_code: str | None = None
    hotel_class: int | None = Field(default=None, ge=0, le=5)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    recommended: bool | None = None
    special_deal: bool | None = None


NormalizedRecord = Annotated[
    (
        NormalizedCountry
        | NormalizedNationality
        | NormalizedLanguage
        | NormalizedCity
        | NormalizedLocation
        | NormalizedRegion
        | NormalizedAirline
        | NormalizedHotel
    ),
    Field(discriminator="record_kind"),
]
