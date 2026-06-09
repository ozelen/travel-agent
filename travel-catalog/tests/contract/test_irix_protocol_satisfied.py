"""Contract test: ``IrixHotelsSearchClient`` satisfies ``HotelsSearchClient``.

This test exercises the full protocol surface (``shortlist``,
``start_search``, ``poll_search``, ``get_results``) through respx-mocked
HTTP calls and asserts the return types are the exact dataclasses the
protocol declares. It complements the unit tests by treating the class
as a black box behind the protocol — no internal helpers are imported.
"""

from __future__ import annotations

from datetime import date

import httpx
import pytest
import respx

from tests.unit.integrations.irix.fixtures import (  # type: ignore[import-not-found]
    OAUTH_TOKEN_RESPONSE,
    PROGRESS_RESPONSE_DONE,
    RESULTS_RESPONSE,
    SEARCH_START_RESPONSE,
    SYNC_RESPONSE_WITH_OFFERS,
)
from travel_catalog.apps.mcp_tools.hotels_search_client import (
    HotelsSearchClient,
    NormalizedOffer,
    RefinedFilters,
    SearchPage,
    SearchRequest,
    SearchRunHandle,
    ShortlistRequest,
    ShortlistResponse,
)
from travel_catalog.integrations.irix import client_impl as ci
from travel_catalog.integrations.irix import nationality_resolver
from travel_catalog.integrations.irix.client import IrixHotelsClient
from travel_catalog.integrations.irix.client_impl import IrixHotelsSearchClient

BASE_URL = "https://reseller.example/reseller/api"
TOKEN_URL = "https://reseller.example/reseller/oauth/token"


@pytest.fixture(autouse=True)
def _patch_nationality_resolver(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        nationality_resolver,
        "resolve_iso_to_irix_nationality",
        lambda iso: 107,
    )
    monkeypatch.setattr(ci, "resolve_iso_to_irix_nationality", lambda iso: 107)


def _build() -> HotelsSearchClient:
    http = IrixHotelsClient(
        base_url=BASE_URL,
        token_url=TOKEN_URL,
        client_id="id",
        client_secret="secret",
        scopes="read:hotels-search",
        request_timeout_seconds=2.0,
        token_refresh_skew_seconds=10,
    )
    return IrixHotelsSearchClient(http_client=http)


@respx.mock
def test_irix_client_satisfies_full_hotels_search_client_protocol():
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json=OAUTH_TOKEN_RESPONSE)
    )
    respx.post(f"{BASE_URL}/hotels/v1/search/sync").mock(
        return_value=httpx.Response(200, json=SYNC_RESPONSE_WITH_OFFERS)
    )
    respx.post(f"{BASE_URL}/hotels/v1/search/start").mock(
        return_value=httpx.Response(200, json=SEARCH_START_RESPONSE)
    )
    respx.get(f"{BASE_URL}/hotels/v1/search/progress").mock(
        return_value=httpx.Response(200, json=PROGRESS_RESPONSE_DONE)
    )
    respx.get(f"{BASE_URL}/hotels/v1/search/results/5b7d2-srk-abc").mock(
        return_value=httpx.Response(200, json=RESULTS_RESPONSE)
    )

    client = _build()

    # --- shortlist
    sr = client.shortlist(
        ShortlistRequest(
            hotel_provider_ids=["985697", "1234567"],
            check_in=date(2026, 7, 1),
            check_out=date(2026, 7, 3),
            occupancy={
                "leader_nationality_iso": "IQ",
                "rooms": [{"adults": 2, "children_ages": []}],
            },
        )
    )
    assert isinstance(sr, ShortlistResponse)
    assert sr.requested_count == 2
    assert sr.returned_count == 1
    assert sr.no_availability == ["1234567"]
    assert all(isinstance(o, NormalizedOffer) for o in sr.offers)

    # --- start_search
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
    assert isinstance(handle, SearchRunHandle)
    assert handle.status == "running"
    assert handle.provider_run_ref == "5b7d2-srk-abc"
    assert set(handle.provider_tokens) == {"progress", "results"}

    # --- poll_search
    polled = client.poll_search(handle)
    assert isinstance(polled, SearchRunHandle)
    assert polled.status == "ready"
    assert polled.catalog_run_id == handle.catalog_run_id  # handle id stable

    # --- get_results
    page = client.get_results(
        polled,
        filters=RefinedFilters(price_min=10.0, refundable_only=False),
        sort="price",
        page=1,
        page_size=20,
        currency="USD",
    )
    assert isinstance(page, SearchPage)
    assert page.page == 1
    assert page.page_size == 20
    assert page.total >= 1
    assert all(isinstance(o, NormalizedOffer) for o in page.offers)
