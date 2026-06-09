"""Reference-data reader services.

Thin pass-through helpers over the loader-managed reference tables.
These are intentionally minimal — TA-007 owns the MCP tool wiring and
will decide whether richer query helpers live here or in
``mcp_tools.services``.

Write paths are owned by the ingestion loader
(``data-ingestion/src/ingest/loaders/upsert.py``); nothing in this
module mutates rows.
"""

from __future__ import annotations

from collections.abc import Iterable

from .models import (
    Airline,
    City,
    Country,
    Hotel,
    Language,
    Location,
    Nationality,
    Region,
)


# --- list helpers ---------------------------------------------------------


def list_countries(provider: str | None = None) -> Iterable[Country]:
    qs = Country.objects.all()
    if provider:
        qs = qs.filter(provider=provider)
    return qs.order_by("iso")


def list_nationalities(provider: str | None = None) -> Iterable[Nationality]:
    qs = Nationality.objects.all()
    if provider:
        qs = qs.filter(provider=provider)
    return qs.order_by("iso")


def list_languages(provider: str | None = None) -> Iterable[Language]:
    qs = Language.objects.all()
    if provider:
        qs = qs.filter(provider=provider)
    return qs.order_by("code")


def list_cities(
    provider: str | None = None,
    country_natural_key: str | None = None,
) -> Iterable[City]:
    qs = City.objects.all()
    if provider:
        qs = qs.filter(provider=provider)
    if country_natural_key:
        qs = qs.filter(country_natural_key=country_natural_key)
    return qs.order_by("name")


def list_locations(
    provider: str | None = None,
    city_natural_key: str | None = None,
) -> Iterable[Location]:
    qs = Location.objects.all()
    if provider:
        qs = qs.filter(provider=provider)
    if city_natural_key:
        qs = qs.filter(city_natural_key=city_natural_key)
    return qs.order_by("name")


def list_regions(
    provider: str | None = None,
    country_natural_key: str | None = None,
) -> Iterable[Region]:
    qs = Region.objects.all()
    if provider:
        qs = qs.filter(provider=provider)
    if country_natural_key:
        qs = qs.filter(country_natural_key=country_natural_key)
    return qs.order_by("name")


def list_airlines(provider: str | None = None) -> Iterable[Airline]:
    qs = Airline.objects.all()
    if provider:
        qs = qs.filter(provider=provider)
    return qs.order_by("iata")


def list_hotels(
    provider: str | None = None,
    city_natural_key: str | None = None,
) -> Iterable[Hotel]:
    qs = Hotel.objects.all()
    if provider:
        qs = qs.filter(provider=provider)
    if city_natural_key:
        qs = qs.filter(city_natural_key=city_natural_key)
    return qs.order_by("name")


# --- single-row lookups by natural_key ------------------------------------


def get_country_by_natural_key(provider: str, natural_key: str) -> Country | None:
    return Country.objects.filter(provider=provider, natural_key=natural_key).first()


def get_city_by_natural_key(provider: str, natural_key: str) -> City | None:
    return City.objects.filter(provider=provider, natural_key=natural_key).first()


def get_location_by_natural_key(provider: str, natural_key: str) -> Location | None:
    return Location.objects.filter(provider=provider, natural_key=natural_key).first()


def get_airline_by_natural_key(provider: str, natural_key: str) -> Airline | None:
    return Airline.objects.filter(provider=provider, natural_key=natural_key).first()


def get_hotel_by_natural_key(provider: str, natural_key: str) -> Hotel | None:
    return Hotel.objects.filter(provider=provider, natural_key=natural_key).first()


# NOTE: MCP tool wiring (input/output schemas, authorization, freshness
# envelopes, audit logging) is intentionally NOT done here — TA-007
# owns that. The functions above are the read-side seam those tools
# will call once they are built.
