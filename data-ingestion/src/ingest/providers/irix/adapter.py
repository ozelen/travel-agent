"""IRIX :class:`ProviderAdapter` implementation.

Wires the generic adapter contract onto the IRIX Mapping API client +
normalize layer. Each ``fetch_*`` method yields one normalized model per
record; pagination + HTML decoding live in the endpoint + normalize
modules, never here.

Records that the normalize layer cannot turn into a stable natural key
(e.g. country with ``iso == null``) are skipped here with a structured
warning so the loader never sees ``None``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TypeVar

import structlog

from ingest.normalize import (
    NormalizedAirline,
    NormalizedCity,
    NormalizedCountry,
    NormalizedHotel,
    NormalizedLanguage,
    NormalizedLocation,
    NormalizedNationality,
    NormalizedRegion,
)
from ingest.providers.irix import endpoints, normalize
from ingest.providers.irix.client import IrixClient

_log = structlog.get_logger(__name__)

_TIn = TypeVar("_TIn")
_TOut = TypeVar("_TOut")


def _normalize_stream(
    concern: str,
    items: Iterator[_TIn],
    fn: Callable[[_TIn], _TOut | None],
) -> Iterator[_TOut]:
    """Yield normalized records, log a single rollup warning per skip-batch.

    Per-record warnings would drown the logs at production scale (Mapping
    list endpoints are 100k+ rows). We log every record skipped at DEBUG
    and emit a final rollup at WARN with the skip count.
    """

    skipped = 0
    for raw in items:
        out = fn(raw)
        if out is None:
            skipped += 1
            _log.debug(
                "ingest.adapter.record_skipped",
                provider="irix",
                concern=concern,
                reason="no-stable-natural-key",
            )
            continue
        yield out
    if skipped:
        _log.warning(
            "ingest.adapter.records_skipped",
            provider="irix",
            concern=concern,
            skipped=skipped,
        )


class IrixAdapter:
    """Adapter conforming to :class:`ingest.providers.ProviderAdapter`."""

    name = "irix"

    def __init__(self, client: IrixClient | None = None) -> None:
        self._client = client or IrixClient()

    def authenticate(self) -> None:
        """Force a token fetch up-front so downstream errors are auth-clean."""

        self._client.get_token()

    # --- reference data --------------------------------------------------

    def fetch_countries(self) -> Iterator[NormalizedCountry]:
        yield from _normalize_stream(
            "countries", endpoints.list_countries(self._client), normalize.normalize_country
        )

    def fetch_nationalities(self) -> Iterator[NormalizedNationality]:
        yield from _normalize_stream(
            "nationalities",
            endpoints.list_nationalities(self._client),
            normalize.normalize_nationality,
        )

    def fetch_languages(self) -> Iterator[NormalizedLanguage]:
        yield from _normalize_stream(
            "languages", endpoints.list_languages(self._client), normalize.normalize_language
        )

    # --- geo -------------------------------------------------------------

    def fetch_cities(self) -> Iterator[NormalizedCity]:
        yield from _normalize_stream(
            "cities", endpoints.list_cities(self._client), normalize.normalize_city
        )

    def fetch_locations(self) -> Iterator[NormalizedLocation]:
        yield from _normalize_stream(
            "locations", endpoints.list_locations(self._client), normalize.normalize_location
        )

    def fetch_regions(self) -> Iterator[NormalizedRegion]:
        yield from _normalize_stream(
            "regions", endpoints.list_regions(self._client), normalize.normalize_region
        )

    # --- transport / hotels ----------------------------------------------

    def fetch_airlines(self) -> Iterator[NormalizedAirline]:
        yield from _normalize_stream(
            "airlines", endpoints.list_airlines(self._client), normalize.normalize_airline
        )

    def fetch_hotels(self) -> Iterator[NormalizedHotel]:
        yield from _normalize_stream(
            "hotels", endpoints.list_hotels(self._client), normalize.normalize_hotel
        )
