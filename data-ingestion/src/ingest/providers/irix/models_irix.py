"""IRIX-shaped response models.

These models live ONLY inside the IRIX provider package; they must never
appear in loader / task / normalize public types. The shapes mirror the
real IRIX Mapping API (see ``data-ingestion/docs/providers/irix.md`` and
captured probe samples under ``infra/scripts/irix-samples/mapping/``).

Every model uses ``extra="ignore"`` so spec evolution (added/renamed
fields we don't need yet) does not break ingestion.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _IrixBase(BaseModel):
    """Permissive base — IRIX often adds fields we don't model yet."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)


# --- OAuth ----------------------------------------------------------------


class IrixOAuthTokenResponse(_IrixBase):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int = Field(ge=1, description="Seconds until expiry.")
    scope: str | None = None


# --- HAL helpers ----------------------------------------------------------


class IrixHalLink(_IrixBase):
    href: str


class IrixHalLinks(_IrixBase):
    """Minimal `_links` shape — only ``self`` and ``next`` are load-bearing."""

    self_: IrixHalLink | None = Field(default=None, alias="self")
    next_: IrixHalLink | None = Field(default=None, alias="next")
    prev: IrixHalLink | None = None
    first: IrixHalLink | None = None
    last: IrixHalLink | None = None


class IrixHalEnvelope(_IrixBase):
    """HAL list envelope.

    The ``_embedded`` map is left as a raw dict because each collection has
    a different plural key (``countries`` vs ``hotels`` etc.) — the
    endpoint helpers slice it by the known key before validating items.
    """

    embedded: dict[str, list[dict[str, Any]]] = Field(default_factory=dict, alias="_embedded")
    links: IrixHalLinks = Field(default_factory=IrixHalLinks, alias="_links")
    page: int = Field(default=1, alias="_page")
    page_count: int = Field(default=0, alias="_page_count")
    total_items: int = Field(default=0, alias="_total_items")


# --- Per-collection item shapes ------------------------------------------


class _IrixSelfLink(_IrixBase):
    """Sub-object used by every collection's per-item ``_links``."""

    self_: IrixHalLink | None = Field(default=None, alias="self")


class _IrixItemBase(_IrixBase):
    """Common per-item header — only the self-link is load-bearing."""

    links: _IrixSelfLink = Field(default_factory=_IrixSelfLink, alias="_links")

    @property
    def self_href(self) -> str | None:
        return self.links.self_.href if self.links.self_ else None


class IrixGeolocation(_IrixBase):
    latitude: float | None = None
    longitude: float | None = None


class IrixCountry(_IrixItemBase):
    # Real-IRIX rows with iso/name == null exist in the wild; the normalize
    # layer skips them (no stable natural key) but the adapter must not 500.
    id: int
    iso: str | None = None
    name: str | None = None
    services: list[str] = Field(default_factory=list)


class IrixNationality(_IrixItemBase):
    id: int
    iso: str | None = Field(default=None, alias="ISO")
    name: str | None = None


class IrixCountryRef(_IrixBase):
    """Embedded country reference inside a hotel master row."""

    id: int
    iso: str | None = None
    name: str | None = None


class IrixCityRef(_IrixBase):
    """Embedded city reference inside a hotel master row."""

    id: int
    name: str | None = None
    country_id: int | None = Field(default=None, alias="countryId")


class IrixCity(_IrixItemBase):
    id: int
    name: str | None = None
    code: str | None = None
    country_id: int | None = Field(default=None, alias="countryId")
    geolocation: IrixGeolocation | None = None
    services: list[str] = Field(default_factory=list)


class IrixLocation(_IrixItemBase):
    id: int
    name: str | None = None
    code: str | None = None
    city_id: int | None = Field(default=None, alias="cityId")
    geolocation: IrixGeolocation | None = None
    type: str | None = None
    search_area: float | None = Field(default=None, alias="searchArea")
    services: list[str] = Field(default_factory=list)


class IrixRegion(_IrixItemBase):
    """Placeholder model — the probe returns no rows today.

    Kept permissive so when the field set firms up the adapter does not
    explode on first contact.
    """

    id: int
    name: str | None = None
    country_id: int | None = Field(default=None, alias="countryId")


class IrixAirline(_IrixItemBase):
    code: str | None = None  # IATA 2-char (real data has null rows)
    name: str | None = None
    logo_url: str | None = Field(default=None, alias="logoUrl")


class IrixLanguage(_IrixBase):
    """Languages are returned in a flat ``{"languages": [...]}`` envelope.

    No HAL links / pagination — the probe shows the whole set in one
    response.
    """

    code: str | None = None
    name: str | None = None


class IrixHotel(_IrixItemBase):
    id: int
    name: str | None = None
    address: str | None = None
    telephone: str | None = None
    email: str | None = None
    fax: str | None = None
    zip_code: str | None = Field(default=None, alias="zipCode")
    stars: int | None = None
    country: IrixCountryRef | None = None
    city: IrixCityRef | None = None
    geolocation: IrixGeolocation | None = None
    recommended: bool | None = None
    special_deal: bool | None = Field(default=None, alias="specialDeal")
