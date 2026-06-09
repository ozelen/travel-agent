"""Idempotent upserters per concern.

Each upserter:

* Uses Postgres ``INSERT ... ON CONFLICT (provider, natural_key) DO UPDATE``
  so re-runs of the same payload are no-ops on the unchanged columns and
  refresh ``freshness`` + ``loaded_at`` on every run.
* Wraps the batch in a single transaction so partial failures roll back
  the affected rows but not the whole job (the caller decides whether to
  retry the batch or split it).
* Returns the count of rows written so callers can log + emit metrics.

Natural-key conventions (mirrors ``ingest/normalize/models.py``):

* ``countries``, ``nationalities``: ``iso:<ISO 3166-1 alpha-2>``
* ``languages``: ``lang:<IETF tag>``
* ``airlines``: ``iata:<IATA 2-char>``
* ``cities`` / ``locations`` / ``regions`` / ``hotels``:
  ``<provider>:<concern>:<provider_id>``

FK ordering enforced upstream by the task scheduler — see
``docs/adapter-contract.md``:

    countries → nationalities → languages → cities → locations →
    regions → airlines → hotels

Tables are defined by TA-004 (Travel Catalog migrations); the columns
referenced here are the contract — Travel Catalog must keep them in sync.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

import structlog
from sqlalchemy import Engine, text

from ingest.normalize.models import (
    NormalizedAirline,
    NormalizedCity,
    NormalizedCountry,
    NormalizedHotel,
    NormalizedLanguage,
    NormalizedLocation,
    NormalizedNationality,
    NormalizedRegion,
)

log = structlog.get_logger(__name__)


def _common_row(record: Any) -> dict[str, Any]:
    """Shared columns every catalog table gets (freshness + provider_meta)."""

    return {
        "provider": record.provider_meta.provider,
        "natural_key": record.natural_key,
        "provider_id": record.provider_meta.provider_id,
        "provider_url": record.provider_meta.provider_url,
        "raw_payload_ref": record.provider_meta.raw_payload_ref,
        "freshness": json.dumps(record.freshness.model_dump(mode="json")),
        "source_timestamp": record.freshness.source_timestamp,
        "loaded_at": record.freshness.loaded_at,
        "expires_at": record.freshness.expires_at,
    }


def _upsert(
    engine: Engine,
    sql: str,
    rows: list[dict[str, Any]],
    *,
    concern: str,
) -> int:
    if not rows:
        return 0
    with engine.begin() as conn:
        conn.execute(text(sql), rows)
    log.info("ingest.upsert", concern=concern, written=len(rows))
    return len(rows)


# --- countries ------------------------------------------------------------

_COUNTRIES_SQL = """
INSERT INTO catalog_countries (
    provider, natural_key, provider_id, provider_url, raw_payload_ref,
    iso, name, services,
    freshness, source_timestamp, loaded_at, expires_at
) VALUES (
    :provider, :natural_key, :provider_id, :provider_url, :raw_payload_ref,
    :iso, :name, CAST(:services AS jsonb),
    CAST(:freshness AS jsonb), :source_timestamp, :loaded_at, :expires_at
)
ON CONFLICT (provider, natural_key) DO UPDATE SET
    provider_id = EXCLUDED.provider_id,
    provider_url = EXCLUDED.provider_url,
    raw_payload_ref = EXCLUDED.raw_payload_ref,
    iso = EXCLUDED.iso,
    name = EXCLUDED.name,
    services = EXCLUDED.services,
    freshness = EXCLUDED.freshness,
    source_timestamp = EXCLUDED.source_timestamp,
    loaded_at = EXCLUDED.loaded_at,
    expires_at = EXCLUDED.expires_at
"""


def upsert_countries(engine: Engine, records: Iterable[NormalizedCountry]) -> int:
    rows = [
        _common_row(r) | {"iso": r.iso, "name": r.name, "services": json.dumps(r.services)}
        for r in records
    ]
    return _upsert(engine, _COUNTRIES_SQL, rows, concern="countries")


# --- nationalities --------------------------------------------------------

_NATIONALITIES_SQL = """
INSERT INTO catalog_nationalities (
    provider, natural_key, provider_id, provider_url, raw_payload_ref,
    iso, name,
    freshness, source_timestamp, loaded_at, expires_at
) VALUES (
    :provider, :natural_key, :provider_id, :provider_url, :raw_payload_ref,
    :iso, :name,
    CAST(:freshness AS jsonb), :source_timestamp, :loaded_at, :expires_at
)
ON CONFLICT (provider, natural_key) DO UPDATE SET
    provider_id = EXCLUDED.provider_id,
    provider_url = EXCLUDED.provider_url,
    raw_payload_ref = EXCLUDED.raw_payload_ref,
    iso = EXCLUDED.iso,
    name = EXCLUDED.name,
    freshness = EXCLUDED.freshness,
    source_timestamp = EXCLUDED.source_timestamp,
    loaded_at = EXCLUDED.loaded_at,
    expires_at = EXCLUDED.expires_at
"""


def upsert_nationalities(engine: Engine, records: Iterable[NormalizedNationality]) -> int:
    rows = [_common_row(r) | {"iso": r.iso, "name": r.name} for r in records]
    return _upsert(engine, _NATIONALITIES_SQL, rows, concern="nationalities")


# --- languages ------------------------------------------------------------

_LANGUAGES_SQL = """
INSERT INTO catalog_languages (
    provider, natural_key, provider_id, provider_url, raw_payload_ref,
    code, name,
    freshness, source_timestamp, loaded_at, expires_at
) VALUES (
    :provider, :natural_key, :provider_id, :provider_url, :raw_payload_ref,
    :code, :name,
    CAST(:freshness AS jsonb), :source_timestamp, :loaded_at, :expires_at
)
ON CONFLICT (provider, natural_key) DO UPDATE SET
    provider_id = EXCLUDED.provider_id,
    provider_url = EXCLUDED.provider_url,
    raw_payload_ref = EXCLUDED.raw_payload_ref,
    code = EXCLUDED.code,
    name = EXCLUDED.name,
    freshness = EXCLUDED.freshness,
    source_timestamp = EXCLUDED.source_timestamp,
    loaded_at = EXCLUDED.loaded_at,
    expires_at = EXCLUDED.expires_at
"""


def upsert_languages(engine: Engine, records: Iterable[NormalizedLanguage]) -> int:
    rows = [_common_row(r) | {"code": r.code, "name": r.name} for r in records]
    return _upsert(engine, _LANGUAGES_SQL, rows, concern="languages")


# --- cities ---------------------------------------------------------------

_CITIES_SQL = """
INSERT INTO catalog_cities (
    provider, natural_key, provider_id, provider_url, raw_payload_ref,
    name, code, country_natural_key, latitude, longitude, services,
    freshness, source_timestamp, loaded_at, expires_at
) VALUES (
    :provider, :natural_key, :provider_id, :provider_url, :raw_payload_ref,
    :name, :code, :country_natural_key, :latitude, :longitude,
    CAST(:services AS jsonb),
    CAST(:freshness AS jsonb), :source_timestamp, :loaded_at, :expires_at
)
ON CONFLICT (provider, natural_key) DO UPDATE SET
    provider_id = EXCLUDED.provider_id,
    provider_url = EXCLUDED.provider_url,
    raw_payload_ref = EXCLUDED.raw_payload_ref,
    name = EXCLUDED.name,
    code = EXCLUDED.code,
    country_natural_key = EXCLUDED.country_natural_key,
    latitude = EXCLUDED.latitude,
    longitude = EXCLUDED.longitude,
    services = EXCLUDED.services,
    freshness = EXCLUDED.freshness,
    source_timestamp = EXCLUDED.source_timestamp,
    loaded_at = EXCLUDED.loaded_at,
    expires_at = EXCLUDED.expires_at
"""


def upsert_cities(engine: Engine, records: Iterable[NormalizedCity]) -> int:
    rows = [
        _common_row(r)
        | {
            "name": r.name,
            "code": r.code,
            "country_natural_key": r.country_natural_key,
            "latitude": r.latitude,
            "longitude": r.longitude,
            "services": json.dumps(r.services),
        }
        for r in records
    ]
    return _upsert(engine, _CITIES_SQL, rows, concern="cities")


# --- locations ------------------------------------------------------------

_LOCATIONS_SQL = """
INSERT INTO catalog_locations (
    provider, natural_key, provider_id, provider_url, raw_payload_ref,
    name, code, type, city_natural_key, latitude, longitude,
    search_area_km, services,
    freshness, source_timestamp, loaded_at, expires_at
) VALUES (
    :provider, :natural_key, :provider_id, :provider_url, :raw_payload_ref,
    :name, :code, :type, :city_natural_key, :latitude, :longitude,
    :search_area_km, CAST(:services AS jsonb),
    CAST(:freshness AS jsonb), :source_timestamp, :loaded_at, :expires_at
)
ON CONFLICT (provider, natural_key) DO UPDATE SET
    provider_id = EXCLUDED.provider_id,
    provider_url = EXCLUDED.provider_url,
    raw_payload_ref = EXCLUDED.raw_payload_ref,
    name = EXCLUDED.name,
    code = EXCLUDED.code,
    type = EXCLUDED.type,
    city_natural_key = EXCLUDED.city_natural_key,
    latitude = EXCLUDED.latitude,
    longitude = EXCLUDED.longitude,
    search_area_km = EXCLUDED.search_area_km,
    services = EXCLUDED.services,
    freshness = EXCLUDED.freshness,
    source_timestamp = EXCLUDED.source_timestamp,
    loaded_at = EXCLUDED.loaded_at,
    expires_at = EXCLUDED.expires_at
"""


def upsert_locations(engine: Engine, records: Iterable[NormalizedLocation]) -> int:
    rows = [
        _common_row(r)
        | {
            "name": r.name,
            "code": r.code,
            "type": r.type,
            "city_natural_key": r.city_natural_key,
            "latitude": r.latitude,
            "longitude": r.longitude,
            "search_area_km": r.search_area_km,
            "services": json.dumps(r.services),
        }
        for r in records
    ]
    return _upsert(engine, _LOCATIONS_SQL, rows, concern="locations")


# --- regions --------------------------------------------------------------

_REGIONS_SQL = """
INSERT INTO catalog_regions (
    provider, natural_key, provider_id, provider_url, raw_payload_ref,
    name, country_natural_key,
    freshness, source_timestamp, loaded_at, expires_at
) VALUES (
    :provider, :natural_key, :provider_id, :provider_url, :raw_payload_ref,
    :name, :country_natural_key,
    CAST(:freshness AS jsonb), :source_timestamp, :loaded_at, :expires_at
)
ON CONFLICT (provider, natural_key) DO UPDATE SET
    provider_id = EXCLUDED.provider_id,
    provider_url = EXCLUDED.provider_url,
    raw_payload_ref = EXCLUDED.raw_payload_ref,
    name = EXCLUDED.name,
    country_natural_key = EXCLUDED.country_natural_key,
    freshness = EXCLUDED.freshness,
    source_timestamp = EXCLUDED.source_timestamp,
    loaded_at = EXCLUDED.loaded_at,
    expires_at = EXCLUDED.expires_at
"""


def upsert_regions(engine: Engine, records: Iterable[NormalizedRegion]) -> int:
    rows = [
        _common_row(r) | {"name": r.name, "country_natural_key": r.country_natural_key}
        for r in records
    ]
    return _upsert(engine, _REGIONS_SQL, rows, concern="regions")


# --- airlines -------------------------------------------------------------

_AIRLINES_SQL = """
INSERT INTO catalog_airlines (
    provider, natural_key, provider_id, provider_url, raw_payload_ref,
    iata, name, logo_url,
    freshness, source_timestamp, loaded_at, expires_at
) VALUES (
    :provider, :natural_key, :provider_id, :provider_url, :raw_payload_ref,
    :iata, :name, :logo_url,
    CAST(:freshness AS jsonb), :source_timestamp, :loaded_at, :expires_at
)
ON CONFLICT (provider, natural_key) DO UPDATE SET
    provider_id = EXCLUDED.provider_id,
    provider_url = EXCLUDED.provider_url,
    raw_payload_ref = EXCLUDED.raw_payload_ref,
    iata = EXCLUDED.iata,
    name = EXCLUDED.name,
    logo_url = EXCLUDED.logo_url,
    freshness = EXCLUDED.freshness,
    source_timestamp = EXCLUDED.source_timestamp,
    loaded_at = EXCLUDED.loaded_at,
    expires_at = EXCLUDED.expires_at
"""


def upsert_airlines(engine: Engine, records: Iterable[NormalizedAirline]) -> int:
    rows = [
        _common_row(r) | {"iata": r.iata, "name": r.name, "logo_url": r.logo_url} for r in records
    ]
    return _upsert(engine, _AIRLINES_SQL, rows, concern="airlines")


# --- hotels ---------------------------------------------------------------

_HOTELS_SQL = """
INSERT INTO catalog_hotels (
    provider, natural_key, provider_id, provider_url, raw_payload_ref,
    name, country_natural_key, city_natural_key,
    address, telephone, email, fax, zip_code,
    hotel_class, latitude, longitude, recommended, special_deal,
    freshness, source_timestamp, loaded_at, expires_at
) VALUES (
    :provider, :natural_key, :provider_id, :provider_url, :raw_payload_ref,
    :name, :country_natural_key, :city_natural_key,
    :address, :telephone, :email, :fax, :zip_code,
    :hotel_class, :latitude, :longitude, :recommended, :special_deal,
    CAST(:freshness AS jsonb), :source_timestamp, :loaded_at, :expires_at
)
ON CONFLICT (provider, natural_key) DO UPDATE SET
    provider_id = EXCLUDED.provider_id,
    provider_url = EXCLUDED.provider_url,
    raw_payload_ref = EXCLUDED.raw_payload_ref,
    name = EXCLUDED.name,
    country_natural_key = EXCLUDED.country_natural_key,
    city_natural_key = EXCLUDED.city_natural_key,
    address = EXCLUDED.address,
    telephone = EXCLUDED.telephone,
    email = EXCLUDED.email,
    fax = EXCLUDED.fax,
    zip_code = EXCLUDED.zip_code,
    hotel_class = EXCLUDED.hotel_class,
    latitude = EXCLUDED.latitude,
    longitude = EXCLUDED.longitude,
    recommended = EXCLUDED.recommended,
    special_deal = EXCLUDED.special_deal,
    freshness = EXCLUDED.freshness,
    source_timestamp = EXCLUDED.source_timestamp,
    loaded_at = EXCLUDED.loaded_at,
    expires_at = EXCLUDED.expires_at
"""


def upsert_hotels(engine: Engine, records: Iterable[NormalizedHotel]) -> int:
    rows = [
        _common_row(r)
        | {
            "name": r.name,
            "country_natural_key": r.country_natural_key,
            "city_natural_key": r.city_natural_key,
            "address": r.address,
            "telephone": r.telephone,
            "email": r.email,
            "fax": r.fax,
            "zip_code": r.zip_code,
            "hotel_class": r.hotel_class,
            "latitude": r.latitude,
            "longitude": r.longitude,
            "recommended": r.recommended,
            "special_deal": r.special_deal,
        }
        for r in records
    ]
    return _upsert(engine, _HOTELS_SQL, rows, concern="hotels")
