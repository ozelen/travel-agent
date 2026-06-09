"""IRIX → normalized model conversion.

Rules enforced here (from ``data-ingestion/docs/providers/irix.md``):

* HTML-decode + ``.strip()`` every user-visible string.
  ``&#039;S-GRAVENZANDE`` becomes ``'S-GRAVENZANDE``.
* Empty strings collapse to ``None`` (IRIX returns ``""`` for absent
  contact info — never carry empty strings into the catalog).
* ``stars`` is clamped into 0–5; out-of-range and ``None`` become
  ``None``.
* ``geolocation`` is dropped (lat + lon → ``None``) when both halves are
  null. Never carry partial coordinates.
* ``provider_meta`` envelope carries ``provider``, ``provider_id``, and
  the HAL ``_links.self.href`` (``provider_url``) so the catalog can
  refetch a row directly.

The output models are defined in :mod:`ingest.normalize.models` and
correspond to the ``ProviderMeta`` + ``Freshness`` shapes documented in
``docs/contracts/json-schema/catalog.json``.
"""

from __future__ import annotations

import html

from ingest.freshness import stamp
from ingest.normalize.models import (
    NormalizedAirline,
    NormalizedCity,
    NormalizedCountry,
    NormalizedHotel,
    NormalizedLanguage,
    NormalizedLocation,
    NormalizedNationality,
    NormalizedRegion,
    ProviderMeta,
)
from ingest.providers.irix.models_irix import (
    IrixAirline,
    IrixCity,
    IrixCountry,
    IrixGeolocation,
    IrixHotel,
    IrixLanguage,
    IrixLocation,
    IrixNationality,
    IrixRegion,
)

PROVIDER_NAME = "irix"

# IRIX → agnostic cabin class. Inverted from DZR's
# ``agnostic-to-irix-cabin-class.const.ts`` (kept here for reference;
# cabin-class is a hotels/flights-API concern, not Mapping).
IRIX_TO_AGNOSTIC_CABIN_CLASS: dict[str, str] = {
    "Y": "economy",
    "W": "premium",
    "C": "business",
    "F": "first",
}


def _clean_str(value: str | None) -> str | None:
    """HTML-decode + strip; empty string → None."""

    if value is None:
        return None
    decoded = html.unescape(value).strip()
    return decoded or None


def _clamp_stars(stars: int | None) -> int | None:
    """0..5 clamp; out-of-range or ``None`` → ``None`` (unrated)."""

    if stars is None:
        return None
    if stars < 0 or stars > 5:
        return None
    return stars


def _geo(loc: IrixGeolocation | None) -> tuple[float | None, float | None]:
    """Return (lat, lon) only when BOTH are present — never partials."""

    if loc is None:
        return None, None
    if loc.latitude is None or loc.longitude is None:
        return None, None
    return loc.latitude, loc.longitude


def _provider_meta(provider_id: str | int, provider_url: str | None) -> ProviderMeta:
    return ProviderMeta(
        provider=PROVIDER_NAME,
        provider_id=str(provider_id),
        provider_url=provider_url,
    )


def _freshness() -> dict:
    """Stamp now — IRIX rows don't carry per-row source timestamps."""

    return stamp(source=PROVIDER_NAME).to_payload()  # type: ignore[return-value]


# --- per-concern normalizers ---------------------------------------------


def normalize_country(item: IrixCountry) -> NormalizedCountry | None:
    """``IrixCountry`` → ``NormalizedCountry``. Returns None when iso is missing
    (no stable natural key possible — caller skips + logs)."""

    if not item.iso:
        return None
    iso = item.iso.upper()
    name = _clean_str(item.name) or iso
    return NormalizedCountry(
        natural_key=f"iso:{iso}",
        provider_meta=_provider_meta(item.id, item.self_href),
        freshness=_freshness(),  # type: ignore[arg-type]
        iso=iso,
        name=name,
        services=list(item.services),
    )


def normalize_nationality(item: IrixNationality) -> NormalizedNationality | None:
    """``IrixNationality`` → ``NormalizedNationality``. None when iso missing."""

    if not item.iso:
        return None
    iso = item.iso.upper()
    name = _clean_str(item.name) or iso
    return NormalizedNationality(
        natural_key=f"iso:{iso}",
        provider_meta=_provider_meta(item.id, item.self_href),
        freshness=_freshness(),  # type: ignore[arg-type]
        iso=iso,
        name=name,
    )


def normalize_language(item: IrixLanguage) -> NormalizedLanguage | None:
    """``IrixLanguage`` → ``NormalizedLanguage``. None when code missing.

    Languages have no HAL self link in the probe sample, so
    ``provider_url`` is ``None``.
    """

    if not item.code:
        return None
    code = item.code.strip()
    if not code:
        return None
    return NormalizedLanguage(
        natural_key=f"lang:{code}",
        provider_meta=_provider_meta(code, None),
        freshness=_freshness(),  # type: ignore[arg-type]
        code=code,
        name=_clean_str(item.name) or code,
    )


def normalize_city(item: IrixCity) -> NormalizedCity | None:
    """``IrixCity`` → ``NormalizedCity``. None when countryId is missing
    (would orphan the row from any country)."""

    if item.country_id is None:
        return None
    lat, lon = _geo(item.geolocation)
    return NormalizedCity(
        natural_key=f"{PROVIDER_NAME}:city:{item.id}",
        provider_meta=_provider_meta(item.id, item.self_href),
        freshness=_freshness(),  # type: ignore[arg-type]
        name=_clean_str(item.name) or f"city-{item.id}",
        code=_clean_str(item.code),
        country_natural_key=f"{PROVIDER_NAME}:country-id:{item.country_id}",
        latitude=lat,
        longitude=lon,
        services=list(item.services),
    )


def normalize_location(item: IrixLocation) -> NormalizedLocation | None:
    """``IrixLocation`` → ``NormalizedLocation`` (airport, station, port…)."""

    lat, lon = _geo(item.geolocation)
    return NormalizedLocation(
        natural_key=f"{PROVIDER_NAME}:location:{item.id}",
        provider_meta=_provider_meta(item.id, item.self_href),
        freshness=_freshness(),  # type: ignore[arg-type]
        name=_clean_str(item.name) or f"location-{item.id}",
        code=_clean_str(item.code),
        type=_clean_str(item.type),
        city_natural_key=(
            f"{PROVIDER_NAME}:city:{item.city_id}" if item.city_id is not None else None
        ),
        latitude=lat,
        longitude=lon,
        search_area_km=item.search_area,
        services=list(item.services),
    )


def normalize_region(item: IrixRegion) -> NormalizedRegion | None:
    """``IrixRegion`` → ``NormalizedRegion`` (placeholder — probe returns [])."""

    return NormalizedRegion(
        natural_key=f"{PROVIDER_NAME}:region:{item.id}",
        provider_meta=_provider_meta(item.id, item.self_href),
        freshness=_freshness(),  # type: ignore[arg-type]
        name=_clean_str(item.name) or f"region-{item.id}",
        country_natural_key=(
            f"{PROVIDER_NAME}:country-id:{item.country_id}" if item.country_id is not None else None
        ),
    )


def normalize_airline(item: IrixAirline) -> NormalizedAirline | None:
    """``IrixAirline`` → ``NormalizedAirline`` (keyed by IATA). None when code missing."""

    if not item.code:
        return None
    iata = item.code.strip().upper()
    if not iata:
        return None
    return NormalizedAirline(
        natural_key=f"iata:{iata}",
        provider_meta=_provider_meta(iata, item.self_href),
        freshness=_freshness(),  # type: ignore[arg-type]
        iata=iata,
        name=_clean_str(item.name) or iata,
        logo_url=_clean_str(item.logo_url),
    )


def normalize_hotel(item: IrixHotel) -> NormalizedHotel | None:
    """``IrixHotel`` (master list) → ``NormalizedHotel``.

    Long-form descriptions / facilities / images are NOT in the master
    list response (per the provider doc) — they require per-hotel detail
    fetches. That fan-out is deferred to a follow-up ticket; this
    normalizer captures the master row only.

    Country / city natural keys reference the parent reference data so
    the loader can enforce FK ordering. Country uses the ISO code when
    present (stable global key); city falls back to the IRIX-scoped key
    used by :func:`normalize_city`.
    """

    lat, lon = _geo(item.geolocation)
    country_natural_key: str | None = None
    if item.country and item.country.iso:
        country_natural_key = f"iso:{item.country.iso.upper()}"
    elif item.country:
        country_natural_key = f"{PROVIDER_NAME}:country-id:{item.country.id}"

    city_natural_key: str | None = None
    if item.city:
        city_natural_key = f"{PROVIDER_NAME}:city:{item.city.id}"

    if country_natural_key is None or city_natural_key is None:
        return None
    return NormalizedHotel(
        natural_key=f"{PROVIDER_NAME}:hotel:{item.id}",
        provider_meta=_provider_meta(item.id, item.self_href),
        freshness=_freshness(),  # type: ignore[arg-type]
        name=_clean_str(item.name) or f"hotel-{item.id}",
        country_natural_key=country_natural_key,
        city_natural_key=city_natural_key,
        address=_clean_str(item.address),
        telephone=_clean_str(item.telephone),
        email=_clean_str(item.email),
        fax=_clean_str(item.fax),
        zip_code=_clean_str(item.zip_code),
        hotel_class=_clamp_stars(item.stars),
        latitude=lat,
        longitude=lon,
        # catalog_hotels.{recommended,special_deal} are NOT NULL with
        # default false; coerce real-IRIX nulls so the upsert doesn't fail.
        recommended=bool(item.recommended),
        special_deal=bool(item.special_deal),
    )
