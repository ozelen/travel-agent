"""Typed wrappers per IRIX hotel endpoint.

Each helper takes an :class:`IrixHotelsClient` (rather than building one)
so unit tests can drop in a stub. The wrappers do nothing but build the
URL / params / headers and parse the response into the pydantic model —
business logic (nationality resolution, normalize, etc.) lives one level
up in ``client_impl.py``.

Token handling per endpoint:

* ``/search/sync`` and ``/search/start`` — Bearer (OAuth) header only.
* ``/search/progress`` — Bearer + ``token=<progress-jwt>`` query param.
* ``/search/results/{srk}`` — Bearer + ``token=<results-jwt>`` query
  param. This is the JWT the IRIX search-start response calls
  ``tokens.results`` (NOT ``tokens.async`` — see the docstring on
  :class:`IrixSearchTokens`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from travel_catalog.integrations.irix.client import IrixHotelsClient
from travel_catalog.integrations.irix.models_irix import (
    IrixProgressResponse,
    IrixSearchResultsResponse,
    IrixSearchStartResponse,
    IrixSearchSyncResponse,
)

# Hotels API base path. Joined with IrixHotelsClient.base_url at runtime.
HOTELS_BASE = "/hotels/v1"


def post_search_sync(
    client: IrixHotelsClient, body: Mapping[str, Any]
) -> IrixSearchSyncResponse:
    """``POST /hotels/v1/search/sync`` — synchronous accommodation search."""

    payload = client.post_json(f"{HOTELS_BASE}/search/sync", json=body)
    return IrixSearchSyncResponse.model_validate(payload)


def post_search_start(
    client: IrixHotelsClient, body: Mapping[str, Any]
) -> IrixSearchStartResponse:
    """``POST /hotels/v1/search/start`` — async destination search."""

    payload = client.post_json(f"{HOTELS_BASE}/search/start", json=body)
    return IrixSearchStartResponse.model_validate(payload)


def get_search_progress(
    client: IrixHotelsClient, *, progress_token: str
) -> IrixProgressResponse:
    """``GET /hotels/v1/search/progress?token=<progress-jwt>``."""

    payload = client.get_json(
        f"{HOTELS_BASE}/search/progress",
        params={"token": progress_token},
    )
    return IrixProgressResponse.model_validate(payload)


def get_search_results(
    client: IrixHotelsClient,
    *,
    srk: str,
    results_token: str,
    query: Mapping[str, Any] | None = None,
) -> IrixSearchResultsResponse:
    """``GET /hotels/v1/search/results/{srk}?token=<results-jwt>&...``.

    The caller is responsible for building the query map — the
    ``client_impl`` layer translates :class:`RefinedFilters` and the
    sort/page/page_size protocol params into IRIX param names.
    """

    params: dict[str, Any] = {"token": results_token}
    if query:
        params.update(query)
    payload = client.get_json(
        f"{HOTELS_BASE}/search/results/{srk}",
        params=params,
    )
    return IrixSearchResultsResponse.model_validate(payload)
