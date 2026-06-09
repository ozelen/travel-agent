"""IRIX HTTP client behaviour around token caching + retries.

Endpoints under test use the real-IRIX Mapping API base
(``/mapping/v1/...``) so the routes stay aligned with what the adapter
sends in production. Token caching, 401 → re-fetch, and 429 → backoff
are the three branches exercised here.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from ingest.providers.irix.client import IrixClient, IrixTransientError
from ingest.settings import IrixSettings

_EMPTY_HAL = {
    "_embedded": {"countries": []},
    "_links": {},
    "_page": 1,
    "_page_count": 0,
    "_total_items": 0,
}


def _settings() -> IrixSettings:
    return IrixSettings(
        base_url="http://fake-irix.test",
        token_url="http://fake-irix.test/oauth/token",
        client_id="cid",
        client_secret="secret",
        scopes="read:mapping",
        request_timeout_seconds=2.0,
        max_retries=3,
        token_refresh_skew_seconds=10,
    )


@respx.mock
def test_token_is_cached_across_calls() -> None:
    token_route = respx.post("http://fake-irix.test/oauth/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "abc",
                "token_type": "Bearer",
                "expires_in": 3600,
                "scope": "read:mapping",
            },
        )
    )
    respx.get("http://fake-irix.test/mapping/v1/countries").mock(
        return_value=httpx.Response(200, json=_EMPTY_HAL)
    )

    client = IrixClient(_settings())
    client.get_json("/mapping/v1/countries")
    client.get_json("/mapping/v1/countries")

    assert token_route.call_count == 1
    client.close()


@respx.mock
def test_429_triggers_retry_then_succeeds() -> None:
    respx.post("http://fake-irix.test/oauth/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "abc", "token_type": "Bearer", "expires_in": 3600},
        )
    )
    route = respx.get("http://fake-irix.test/mapping/v1/countries").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json=_EMPTY_HAL),
        ]
    )

    client = IrixClient(_settings())
    payload = client.get_json("/mapping/v1/countries")

    assert payload == _EMPTY_HAL
    assert route.call_count == 2
    client.close()


@respx.mock
def test_401_invalidates_token_and_raises_transient() -> None:
    respx.post("http://fake-irix.test/oauth/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "abc", "token_type": "Bearer", "expires_in": 3600},
        )
    )
    respx.get("http://fake-irix.test/mapping/v1/countries").mock(return_value=httpx.Response(401))

    client = IrixClient(_settings())

    with pytest.raises(IrixTransientError):
        client.get_json("/mapping/v1/countries")
    # After 401 we should have cleared the token cache.
    assert client._token is None  # noqa: SLF001 — internal state check is the point.
    client.close()
