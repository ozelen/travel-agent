"""Typed wrappers for the IRIX Mapping API endpoints we consume.

Each helper takes an :class:`IrixClient` (rather than building one) so
unit tests can drop in a stub. Pagination is HAL-style — we follow
``_links.next.href`` until it disappears, capped by ``_page_count`` as a
safety belt against infinite loops.

Base path is the Mapping API: ``/reseller/api/mapping/v1`` on production,
``http://fake-irix:9090/mapping/v1`` locally. Endpoints below take the
PATH portion relative to ``IrixClient`` (which carries the base URL).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ingest.providers.irix.client import IrixClient
from ingest.providers.irix.models_irix import (
    IrixAirline,
    IrixCity,
    IrixCountry,
    IrixHalEnvelope,
    IrixHotel,
    IrixLanguage,
    IrixLocation,
    IrixNationality,
    IrixRegion,
)

# Default per-page on paginated endpoints. IRIX caps server-side; treat
# 100 as a safe upper bound and use 50 as the default to keep memory
# pressure low while batching hot enough to amortize round-trips.
_DEFAULT_PER_PAGE = 50
_MAX_PER_PAGE = 100

# Mapping API base — joined with IrixClient.base_url at runtime.
MAPPING_BASE = "/mapping/v1"


def _per_page(value: int | None) -> int:
    raw = value if value is not None else _DEFAULT_PER_PAGE
    return max(1, min(raw, _MAX_PER_PAGE))


def _extract_next_query(href: str | None) -> dict[str, Any] | None:
    """Pull ``page`` + ``perPage`` from a HAL `next` href.

    We re-derive params from the next-link rather than just incrementing
    ``page`` so the client stays aligned with whatever pagination scheme
    the server emits (it currently uses query params, but the spec leaves
    room to switch to opaque cursors).
    """

    if not href:
        return None
    parts = urlsplit(href)
    qs = parse_qs(parts.query)
    params: dict[str, Any] = {}
    if "page" in qs:
        params["page"] = qs["page"][0]
    if "perPage" in qs:
        params["perPage"] = qs["perPage"][0]
    return params or None


def _iter_hal_pages(
    client: IrixClient,
    path: str,
    *,
    embedded_key: str,
    per_page: int | None = None,
) -> Iterator[tuple[IrixHalEnvelope, list[dict[str, Any]]]]:
    """Walk a HAL-paginated collection.

    Yields ``(envelope, items)`` per page so callers can keep the page
    metadata around (for resumable-sync bookkeeping) while iterating
    items.
    """

    pp = _per_page(per_page)
    params: dict[str, Any] | None = {"page": 1, "perPage": pp}
    seen_pages = 0
    while True:
        payload = client.get_json(path, params=params)
        envelope = IrixHalEnvelope.model_validate(payload)
        items = envelope.embedded.get(embedded_key, [])
        yield envelope, items

        seen_pages += 1
        # Defensive cap — if `_page_count` is set we never exceed it.
        if envelope.page_count and seen_pages >= envelope.page_count:
            return
        next_params = _extract_next_query(
            envelope.links.next_.href if envelope.links.next_ else None
        )
        if not next_params:
            return
        params = next_params


# --- per-collection iterators --------------------------------------------


def list_countries(client: IrixClient, *, per_page: int | None = None) -> Iterator[IrixCountry]:
    for _envelope, items in _iter_hal_pages(
        client,
        f"{MAPPING_BASE}/countries",
        embedded_key="countries",
        per_page=per_page,
    ):
        for item in items:
            yield IrixCountry.model_validate(item)


def list_nationalities(
    client: IrixClient, *, per_page: int | None = None
) -> Iterator[IrixNationality]:
    for _envelope, items in _iter_hal_pages(
        client,
        f"{MAPPING_BASE}/nationalities",
        embedded_key="nationalities",
        per_page=per_page,
    ):
        for item in items:
            yield IrixNationality.model_validate(item)


def list_cities(client: IrixClient, *, per_page: int | None = None) -> Iterator[IrixCity]:
    for _envelope, items in _iter_hal_pages(
        client,
        f"{MAPPING_BASE}/cities",
        embedded_key="cities",
        per_page=per_page,
    ):
        for item in items:
            yield IrixCity.model_validate(item)


def list_locations(client: IrixClient, *, per_page: int | None = None) -> Iterator[IrixLocation]:
    for _envelope, items in _iter_hal_pages(
        client,
        f"{MAPPING_BASE}/locations",
        embedded_key="locations",
        per_page=per_page,
    ):
        for item in items:
            yield IrixLocation.model_validate(item)


def list_regions(client: IrixClient, *, per_page: int | None = None) -> Iterator[IrixRegion]:
    for _envelope, items in _iter_hal_pages(
        client,
        f"{MAPPING_BASE}/regions",
        embedded_key="regions",
        per_page=per_page,
    ):
        for item in items:
            yield IrixRegion.model_validate(item)


def list_airlines(client: IrixClient, *, per_page: int | None = None) -> Iterator[IrixAirline]:
    for _envelope, items in _iter_hal_pages(
        client,
        f"{MAPPING_BASE}/airlines",
        embedded_key="airlines",
        per_page=per_page,
    ):
        for item in items:
            yield IrixAirline.model_validate(item)


def list_hotels(client: IrixClient, *, per_page: int | None = None) -> Iterator[IrixHotel]:
    for _envelope, items in _iter_hal_pages(
        client,
        f"{MAPPING_BASE}/hotels",
        embedded_key="hotels",
        per_page=per_page,
    ):
        for item in items:
            yield IrixHotel.model_validate(item)


def list_languages(client: IrixClient) -> Iterator[IrixLanguage]:
    """Languages endpoint is NOT paginated and NOT HAL-enveloped.

    The probe shows a flat ``{"languages": [...]}`` shape — we just call
    once and stream items.
    """

    payload = client.get_json(f"{MAPPING_BASE}/languages")
    for item in payload.get("languages", []):
        yield IrixLanguage.model_validate(item)


# --- single-item helpers --------------------------------------------------


def get_hotel_details(client: IrixClient, hotel_id: int) -> dict[str, Any]:
    """Detail endpoint returns a bare HAL item (no ``_embedded`` wrapper).

    Returned as-is for now; richer descriptions / facilities / images are
    deferred to a follow-up ticket (see `tasks_irix.py` TODO).
    """

    return client.get_json(f"{MAPPING_BASE}/hotels/{hotel_id}/details")
