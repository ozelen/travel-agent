"""Tests for ``travel_catalog.integrations.irix.client`` + ``client_impl``.

These tests stub the network with ``respx``. They cover:

* OAuth token caching: a second call inside the cache window does NOT
  re-fetch the token.
* 401: triggers token invalidation + a retry that re-fetches.
* 429: honours ``Retry-After`` before retrying.
* ``start_search``: parses ``tokens.progress`` + ``tokens.results``
  separately (the load-bearing fix from DZR).
* ``get_results``: builds the correct query string from
  :class:`RefinedFilters` (price range, geofence, facility ids, board
  basis, refundable flag, name contains, pagination).
* ``poll_search``: round-trips status mapping.

The Django ORM is touched only by ``shortlist`` / ``start_search``
(nationality resolution); each test stubs that out via monkeypatch so
the suite doesn't need a database.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import httpx
import pytest
import respx

from travel_catalog.apps.mcp_tools.hotels_search_client import (
    RefinedFilters,
    SearchRequest,
    SearchRunHandle,
    ShortlistRequest,
)
from travel_catalog.integrations.irix import client_impl as ci
from travel_catalog.integrations.irix import nationality_resolver
from travel_catalog.integrations.irix.client import IrixHotelsClient
from travel_catalog.integrations.irix.client_impl import IrixHotelsSearchClient

from .fixtures import (
    OAUTH_TOKEN_RESPONSE,
    PROGRESS_RESPONSE_DONE,
    RESULTS_RESPONSE,
    SEARCH_START_RESPONSE,
    SYNC_RESPONSE_WITH_OFFERS,
)

BASE_URL = "https://reseller.example/reseller/api"
TOKEN_URL = "https://reseller.example/reseller/oauth/token"


@pytest.fixture(autouse=True)
def _patch_nationality_resolver(monkeypatch: pytest.MonkeyPatch):
    """Avoid hitting the ORM — every test treats the resolver as a constant."""

    def _fake(iso: str) -> int:
        if not iso:
            raise nationality_resolver.NationalityResolutionError(iso)
        # Iraq=107 mirrors the DZR hardcoded constant — convenient for assertions.
        return 107

    monkeypatch.setattr(
        nationality_resolver, "resolve_iso_to_irix_nationality", _fake
    )
    monkeypatch.setattr(ci, "resolve_iso_to_irix_nationality", _fake)


def _build_client() -> IrixHotelsSearchClient:
    http = IrixHotelsClient(
        base_url=BASE_URL,
        token_url=TOKEN_URL,
        client_id="test-id",
        client_secret="test-secret",
        scopes="read:hotels-search",
        request_timeout_seconds=2.0,
        token_refresh_skew_seconds=10,
    )
    return IrixHotelsSearchClient(http_client=http)


def _shortlist_req() -> ShortlistRequest:
    return ShortlistRequest(
        hotel_provider_ids=["985697", "1234567"],
        check_in=date(2026, 7, 1),
        check_out=date(2026, 7, 3),
        occupancy={
            "leader_nationality_iso": "IQ",
            "rooms": [{"adults": 2, "children_ages": []}],
        },
    )


# --- OAuth token cache ----------------------------------------------------


@respx.mock
def test_oauth_token_cache_does_not_refetch_within_expiry():
    token_route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=OAUTH_TOKEN_RESPONSE)
    )
    sync_route = respx.post(f"{BASE_URL}/hotels/v1/search/sync").mock(
        return_value=httpx.Response(200, json=SYNC_RESPONSE_WITH_OFFERS)
    )

    client = _build_client()
    client.shortlist(_shortlist_req())
    client.shortlist(_shortlist_req())

    assert token_route.call_count == 1
    assert sync_route.call_count == 2


# --- 401 → token invalidation + refresh -----------------------------------


@respx.mock
def test_401_invalidates_token_and_refetches():
    token_route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=OAUTH_TOKEN_RESPONSE)
    )
    # First call returns 401, second call (post-refresh) returns 200.
    sync_route = respx.post(f"{BASE_URL}/hotels/v1/search/sync").mock(
        side_effect=[
            httpx.Response(401, json={"error": "expired"}),
            httpx.Response(200, json=SYNC_RESPONSE_WITH_OFFERS),
        ]
    )

    client = _build_client()
    response = client.shortlist(_shortlist_req())

    assert sync_route.call_count == 2
    # Token was fetched once for the initial call, then re-fetched after
    # the 401 invalidated the cache.
    assert token_route.call_count == 2
    assert response.returned_count == 1


# --- 429 honours Retry-After ---------------------------------------------


@respx.mock
def test_429_honours_retry_after(monkeypatch: pytest.MonkeyPatch):
    sleep_calls: list[float] = []
    monkeypatch.setattr(
        "travel_catalog.integrations.irix.client.time.sleep",
        lambda secs: sleep_calls.append(secs),
    )

    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=OAUTH_TOKEN_RESPONSE)
    )
    respx.post(f"{BASE_URL}/hotels/v1/search/sync").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "2"}, json={}),
            httpx.Response(200, json=SYNC_RESPONSE_WITH_OFFERS),
        ]
    )

    client = _build_client()
    client.shortlist(_shortlist_req())

    # Our client.time.sleep was called with 2 (capped at 30 anyway).
    assert 2.0 in sleep_calls


# --- start_search reads tokens.progress + tokens.results ------------------


@respx.mock
def test_start_search_uses_progress_and_results_tokens():
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=OAUTH_TOKEN_RESPONSE)
    )
    respx.post(f"{BASE_URL}/hotels/v1/search/start").mock(
        return_value=httpx.Response(200, json=SEARCH_START_RESPONSE)
    )

    client = _build_client()
    handle = client.start_search(
        SearchRequest(
            destination={"city": {"natural_key": "irix:city:48"}},
            check_in=date(2026, 7, 1),
            check_out=date(2026, 7, 3),
            occupancy={
                "leader_nationality_iso": "IQ",
                "rooms": [{"adults": 2, "children_ages": []}],
            },
        )
    )

    # The fix: progress + results are separate JWTs (NOT `async`).
    assert set(handle.provider_tokens) == {"progress", "results"}
    assert handle.provider_tokens["progress"] == SEARCH_START_RESPONSE["tokens"]["progress"]
    assert handle.provider_tokens["results"] == SEARCH_START_RESPONSE["tokens"]["results"]
    assert handle.provider_run_ref == SEARCH_START_RESPONSE["srk"]
    assert handle.status == "running"  # IRIX `IN_PROGRESS` → protocol `running`
    # expires_at was set from the JWT `exp` claim (or default).
    assert handle.expires_at  # non-empty ISO string


@respx.mock
def test_poll_search_maps_status_to_ready():
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=OAUTH_TOKEN_RESPONSE)
    )
    respx.get(f"{BASE_URL}/hotels/v1/search/progress").mock(
        return_value=httpx.Response(200, json=PROGRESS_RESPONSE_DONE)
    )

    handle = SearchRunHandle(
        catalog_run_id="run-1",
        status="running",
        progress_percent=0,
        total_hotels=0,
        total_offers=0,
        expires_at="2099-01-01T00:00:00+00:00",
        provider_run_ref="5b7d2-srk-abc",
        provider_tokens={"progress": "prog-token", "results": "res-token"},
    )
    refreshed = _build_client().poll_search(handle)

    assert refreshed.status == "ready"
    assert refreshed.progress_percent == 100
    assert refreshed.total_hotels == 42
    assert refreshed.total_offers == 137


# --- get_results query-string mapping -------------------------------------


@respx.mock
def test_get_results_builds_query_string_from_refined_filters():
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=OAUTH_TOKEN_RESPONSE)
    )
    route = respx.get(
        f"{BASE_URL}/hotels/v1/search/results/5b7d2-srk-abc"
    ).mock(return_value=httpx.Response(200, json=RESULTS_RESPONSE))

    handle = SearchRunHandle(
        catalog_run_id="run-1",
        status="ready",
        progress_percent=100,
        total_hotels=42,
        total_offers=137,
        expires_at="2099-01-01T00:00:00+00:00",
        provider_run_ref="5b7d2-srk-abc",
        provider_tokens={"progress": "prog-token", "results": "res-token"},
    )

    filters = RefinedFilters(
        price_min=50.0,
        price_max=500.0,
        geofence={"latitude": 51.5, "longitude": -0.1, "radius_km": 5.0},
        facility_ids=[12, 34],
        category_ids=[1],
        type_ids=[7, 9],
        board_basis=["BB", "HB"],
        refundable_only=True,
        classifications=[3, 4, 5],
        name_contains="palace",
    )
    page = _build_client().get_results(
        handle, filters=filters, sort="stars", page=2, page_size=25, currency="EUR"
    )

    assert page.total == 1
    assert page.page == 2
    assert page.has_more is False

    call = route.calls.last
    sent: dict[str, Any] = dict(call.request.url.params)
    assert sent["token"] == "res-token"
    assert sent["page"] == "2"
    assert sent["perPage"] == "25"
    assert sent["sortField"] == "stars"
    assert sent["sortOrder"] == "ASC"
    assert sent["currency"] == "EUR"
    assert sent["priceRange[min]"] == "50.0"
    assert sent["priceRange[max]"] == "500.0"
    assert sent["geofence[latitude]"] == "51.5"
    assert sent["geofence[longitude]"] == "-0.1"
    assert sent["geofence[radius]"] == "5.0"
    assert sent["hotelFacilityIds"] == "12,34"
    assert sent["hotelCategoryIds"] == "1"
    assert sent["hotelTypeIds"] == "7,9"
    assert sent["boardBasis"] == "BB,HB"
    assert sent["excludeNonRefundable"] == "1"
    assert sent["hotelClassifications"] == "3,4,5"
    assert sent["hotelName"] == "palace"


# --- shortlist body shape -------------------------------------------------


@respx.mock
def test_shortlist_sends_resolved_nationality_and_room_payload():
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=OAUTH_TOKEN_RESPONSE)
    )
    route = respx.post(f"{BASE_URL}/hotels/v1/search/sync").mock(
        return_value=httpx.Response(200, json=SYNC_RESPONSE_WITH_OFFERS)
    )

    client = _build_client()
    client.shortlist(_shortlist_req())

    body = route.calls.last.request.content.decode()
    import json as _json

    sent = _json.loads(body)
    assert sent["accommodation"] == [985697, 1234567]
    assert sent["checkIn"] == "2026-07-01"
    assert sent["checkOut"] == "2026-07-03"
    assert sent["occupancy"]["leaderNationality"] == 107  # resolved from "IQ"
    assert sent["occupancy"]["rooms"] == [{"adults": 2, "childrenAges": []}]
    assert sent["sellingChannel"] == "B2B"
    assert sent["availableOnly"] is True
