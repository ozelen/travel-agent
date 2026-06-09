"""IRIX → normalized model conversions.

Fixtures live under ``infra/docker/fake-irix/fixtures/`` as full HAL
envelopes (the same files the fake server returns); each test slices
``_embedded.<plural>`` to get raw item dicts.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ingest.providers.irix.models_irix import (
    IrixAirline,
    IrixCity,
    IrixCountry,
    IrixHotel,
    IrixLanguage,
    IrixLocation,
    IrixNationality,
)
from ingest.providers.irix.normalize import (
    PROVIDER_NAME,
    normalize_airline,
    normalize_city,
    normalize_country,
    normalize_hotel,
    normalize_language,
    normalize_location,
    normalize_nationality,
)
from tests.conftest import FIXTURES_DIR


def _load_embedded(name: str) -> list[dict]:
    payload = json.loads((FIXTURES_DIR / f"{name}.json").read_text())
    return payload["_embedded"][name]


def _load_languages() -> list[dict]:
    payload = json.loads((FIXTURES_DIR / "languages.json").read_text())
    return payload["languages"]


# --- country --------------------------------------------------------------


def test_normalize_country_uses_iso_natural_key_and_carries_provider_url() -> None:
    raw = _load_embedded("countries")[0]
    item = IrixCountry.model_validate(raw)

    result = normalize_country(item)

    assert result.iso == "AF"
    assert result.natural_key == "iso:AF"
    assert result.provider_meta.provider == PROVIDER_NAME
    assert result.provider_meta.provider_id == "4"
    # HAL self link is carried into provider_meta so the catalog can refetch.
    assert result.provider_meta.provider_url is not None
    assert result.provider_meta.provider_url.endswith("/countries/4")
    assert result.services == ["air", "hotel"]
    assert result.freshness.expires_at > result.freshness.loaded_at


# --- nationality ----------------------------------------------------------


def test_normalize_nationality_reads_iso_alias() -> None:
    """Nationality uses uppercase ``ISO`` (not ``iso``); aliasing must work."""

    raw = _load_embedded("nationalities")[0]
    item = IrixNationality.model_validate(raw)

    result = normalize_nationality(item)

    assert result.iso == "AF"
    assert result.natural_key == "iso:AF"
    assert result.name == "Afghanistan"


# --- language -------------------------------------------------------------


def test_normalize_language_uses_code_natural_key_and_strips_trailing_whitespace() -> None:
    raws = _load_languages()
    # "en_GB" has a trailing space in the real probe — confirm we trim it.
    en_gb = next(r for r in raws if r["code"] == "en_GB")
    result = normalize_language(IrixLanguage.model_validate(en_gb))

    assert result.code == "en_GB"
    assert result.natural_key == "lang:en_GB"
    assert result.name == "English"  # trimmed
    # Languages have no HAL self link in the probe sample.
    assert result.provider_meta.provider_url is None


# --- city -----------------------------------------------------------------


def test_normalize_city_html_decodes_name_and_drops_null_geolocation() -> None:
    """The probe shows ``&#039;S-GRAVENZANDE`` — we must decode + trim."""

    raws = _load_embedded("cities")
    encoded = next(r for r in raws if "GRAVENZANDE" in r["name"])
    result = normalize_city(IrixCity.model_validate(encoded))

    assert result.name == "'S-GRAVENZANDE"
    # Geolocation has both halves null → dropped entirely.
    assert result.latitude is None
    assert result.longitude is None
    assert result.country_natural_key == f"{PROVIDER_NAME}:country-id:153"
    assert result.natural_key.startswith(f"{PROVIDER_NAME}:city:")


# --- location -------------------------------------------------------------


def test_normalize_location_preserves_geolocation_when_present() -> None:
    raw = _load_embedded("locations")[0]
    result = normalize_location(IrixLocation.model_validate(raw))

    assert result.code == "BVB"
    assert result.type == "airport"
    assert result.latitude == 2.843767
    assert result.longitude == -60.695362
    assert result.city_natural_key == f"{PROVIDER_NAME}:city:11821"
    assert result.search_area_km == 5.0


def test_normalize_location_drops_partial_geolocation() -> None:
    """Never carry partial coordinates — one missing half collapses both."""

    raw = _load_embedded("locations")[0] | {"geolocation": {"latitude": 12.34, "longitude": None}}
    result = normalize_location(IrixLocation.model_validate(raw))

    assert result.latitude is None
    assert result.longitude is None


# --- airline --------------------------------------------------------------


def test_normalize_airline_uses_iata_natural_key() -> None:
    raw = _load_embedded("airlines")[0]
    result = normalize_airline(IrixAirline.model_validate(raw))

    assert result.iata == "1T"
    assert result.natural_key == "iata:1T"
    assert result.logo_url and result.logo_url.endswith("1T.jpg")


def test_normalize_airline_handles_null_logo_url() -> None:
    """Some airlines (9G in the probe) carry ``logoUrl: null``."""

    raws = _load_embedded("airlines")
    null_logo = next(r for r in raws if r.get("logoUrl") is None)
    result = normalize_airline(IrixAirline.model_validate(null_logo))

    assert result.logo_url is None


# --- hotel ----------------------------------------------------------------


def test_normalize_hotel_trims_leading_space_in_name_and_collapses_empty_contact() -> None:
    """Probe sample BILITOM has a leading space + empty strings for contact."""

    raws = _load_embedded("hotels")
    bilitom = next(r for r in raws if "BILITOM" in r["name"])
    result = normalize_hotel(IrixHotel.model_validate(bilitom))

    assert result.name == "BILITOM HOTEL"  # leading-space trimmed
    # Empty string in IRIX → None in normalized.
    assert result.telephone is None
    assert result.email is None
    assert result.fax is None
    assert result.zip_code is None
    assert result.address is None
    # Country FK uses ISO when present.
    assert result.country_natural_key == "iso:IQ"
    # Stars are within range — no clamping.
    assert result.hotel_class == 4
    # Geolocation has both halves null → dropped.
    assert result.latitude is None
    assert result.longitude is None


def test_normalize_hotel_keeps_real_geolocation_when_both_halves_present() -> None:
    raws = _load_embedded("hotels")
    madeira = next(r for r in raws if "MADEIRA" in r["name"])
    result = normalize_hotel(IrixHotel.model_validate(madeira))

    assert result.latitude == 32.652862
    assert result.longitude == -16.908336


@pytest.mark.parametrize(
    "stars,expected", [(0, 0), (1, 1), (3, 3), (5, 5), (7, None), (-1, None), (None, None)]
)
def test_normalize_hotel_clamps_stars(stars: int | None, expected: int | None) -> None:
    raws = _load_embedded("hotels")
    base = raws[0] | {"stars": stars}
    result = normalize_hotel(IrixHotel.model_validate(base))
    assert result.hotel_class == expected


# --- smoke ---------------------------------------------------------------


def test_all_fixtures_round_trip_through_normalize() -> None:
    """Smoke: every fixture row passes IRIX validation + normalize."""

    for raw in _load_embedded("countries"):
        normalize_country(IrixCountry.model_validate(raw))
    for raw in _load_embedded("nationalities"):
        normalize_nationality(IrixNationality.model_validate(raw))
    for raw in _load_embedded("cities"):
        normalize_city(IrixCity.model_validate(raw))
    for raw in _load_embedded("locations"):
        normalize_location(IrixLocation.model_validate(raw))
    for raw in _load_embedded("airlines"):
        normalize_airline(IrixAirline.model_validate(raw))
    for raw in _load_embedded("hotels"):
        normalize_hotel(IrixHotel.model_validate(raw))
    for raw in _load_languages():
        normalize_language(IrixLanguage.model_validate(raw))


def test_fixtures_directory_resolved() -> None:
    assert FIXTURES_DIR.exists(), FIXTURES_DIR
    for name in (
        "countries",
        "nationalities",
        "languages",
        "cities",
        "locations",
        "regions",
        "airlines",
        "hotels",
    ):
        assert (Path(FIXTURES_DIR) / f"{name}.json").exists(), name
