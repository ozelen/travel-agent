"""IRIX-bound convenience task aliases.

The generic ``ingest.tasks.sync_*`` tasks already accept ``provider_name``,
so these IRIX-specific tasks exist purely so operators can invoke
``ingest.providers.irix.tasks_irix.sync_countries_irix.delay()`` from
the worker shell without remembering provider names.

TODO (TA-?): per-hotel detail fan-out (`/hotels/{id}/details`,
``/images``, ``/descriptions``) lives in a follow-up ticket. The
Mapping Archive endpoint (`read:mapping-archive` scope) is the cheaper
path for a weekly full rebuild — also deferred.
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

# Importing the package registers the IRIX adapter as a side effect.
from ingest.providers import irix as _irix  # noqa: F401
from ingest.tasks.sync_airlines import sync_airlines
from ingest.tasks.sync_cities import sync_cities
from ingest.tasks.sync_countries import sync_countries
from ingest.tasks.sync_hotels import sync_hotels
from ingest.tasks.sync_languages import sync_languages
from ingest.tasks.sync_locations import sync_locations
from ingest.tasks.sync_nationalities import sync_nationalities
from ingest.tasks.sync_regions import sync_regions

_PROVIDER = "irix"


@shared_task(
    name="ingest.providers.irix.tasks_irix.sync_countries_irix",
    queue="ingest.countries",
)
def sync_countries_irix() -> dict[str, Any]:
    return sync_countries.run(_PROVIDER)  # type: ignore[no-any-return]


@shared_task(
    name="ingest.providers.irix.tasks_irix.sync_nationalities_irix",
    queue="ingest.nationalities",
)
def sync_nationalities_irix() -> dict[str, Any]:
    return sync_nationalities.run(_PROVIDER)  # type: ignore[no-any-return]


@shared_task(
    name="ingest.providers.irix.tasks_irix.sync_languages_irix",
    queue="ingest.languages",
)
def sync_languages_irix() -> dict[str, Any]:
    return sync_languages.run(_PROVIDER)  # type: ignore[no-any-return]


@shared_task(
    name="ingest.providers.irix.tasks_irix.sync_cities_irix",
    queue="ingest.cities",
)
def sync_cities_irix() -> dict[str, Any]:
    return sync_cities.run(_PROVIDER)  # type: ignore[no-any-return]


@shared_task(
    name="ingest.providers.irix.tasks_irix.sync_locations_irix",
    queue="ingest.locations",
)
def sync_locations_irix() -> dict[str, Any]:
    return sync_locations.run(_PROVIDER)  # type: ignore[no-any-return]


@shared_task(
    name="ingest.providers.irix.tasks_irix.sync_regions_irix",
    queue="ingest.regions",
)
def sync_regions_irix() -> dict[str, Any]:
    return sync_regions.run(_PROVIDER)  # type: ignore[no-any-return]


@shared_task(
    name="ingest.providers.irix.tasks_irix.sync_airlines_irix",
    queue="ingest.airlines",
)
def sync_airlines_irix() -> dict[str, Any]:
    return sync_airlines.run(_PROVIDER)  # type: ignore[no-any-return]


@shared_task(
    name="ingest.providers.irix.tasks_irix.sync_hotels_irix",
    queue="ingest.hotels",
)
def sync_hotels_irix() -> dict[str, Any]:
    return sync_hotels.run(_PROVIDER)  # type: ignore[no-any-return]
