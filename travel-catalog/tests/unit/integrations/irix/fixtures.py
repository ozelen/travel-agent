"""Hand-crafted IRIX response fixtures for the integration tests.

The on-disk live probe sample (``/tmp/irix-hotels-sync-sample.json``)
returned an empty ``hotels`` list — useful for proving the envelope
parses but useless for exercising the normalize layer. These richer
fixtures match the spec under ``components/schemas/HotelWithOffersType``
and are derived directly from the spec's `examples:` blocks plus the
DZR TS impl's expected fields.

Tests should NOT mutate these dicts in-place. Copy first if you need to
tweak per-test.
"""

from __future__ import annotations

from typing import Any

# A two-hotel sync response: one with offers, one with empty offers.
SYNC_RESPONSE_WITH_OFFERS: dict[str, Any] = {
    "srk": "0f7ed44b-0159-4766-a59c-9a52fe257b75",
    "tokens": {
        "results": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.results.sig",
    },
    "hotels": [
        {
            "index": 985697,
            "name": "Hotel Eos",
            "stars": 4,
            "address": "Sos. Pantelimon 14, sector 2",
            "geolocation": {"latitude": 44.4468, "longitude": 26.1338},
            "recommended": True,
            "specialDeal": False,
            "minPrice": {"value": 125.5, "currency": "USD"},
            "boardBasis": [
                {"code": "RO", "price": {"value": 99.01, "currency": "USD"}},
                {"code": "BB", "price": {"value": 125.5, "currency": "USD"}},
            ],
            "nonRefundable": [
                {"code": "refundable", "price": {"value": 125.5, "currency": "USD"}},
            ],
            "rateTags": ["package"],
            "offers": [
                {
                    "id": "off-1",
                    "rateTags": ["negotiated"],
                    "rooms": [
                        {
                            "index": 0,
                            "name": "Standard Double",
                            "board": "Bed & Breakfast",
                            "boardBasis": "BB",
                            "nonRefundable": False,
                            "rateTags": ["negotiated"],
                            "price": {
                                "selling": {"value": 125.5, "currency": "USD"}
                            },
                        }
                    ],
                    "packages": [
                        {
                            "packageCode": "0",
                            "packageToken": "PKG.TOKEN.A",
                            "price": {
                                "selling": {"value": 125.5, "currency": "USD"}
                            },
                            "packageRooms": [
                                {
                                    "occupancy": {
                                        "adults": 2,
                                        "childrenAges": [],
                                    },
                                    "roomReferences": [
                                        {"roomCode": "0", "roomToken": "RT.0"}
                                    ],
                                }
                            ],
                        }
                    ],
                    "system": {"code": "expediarapid", "alias": "Expedia Rapid"},
                }
            ],
            "details": {
                "id": 985697,
                "name": "Hotel Eos",
                "stars": 4,
                "address": "Sos. Pantelimon 14, sector 2",
                "telephone": "40-724-401833",
                "geolocation": {"latitude": 44.4468, "longitude": 26.1338},
            },
        },
        {
            "index": 1234567,
            "name": "Empty Inn",
            "stars": 3,
            "offers": [],
        },
    ],
    "_links": {
        "self": {
            "href": "https://reseller.travelzone.app/reseller/api/hotels/v1/search/sync"
        }
    },
}


# Search-start response. The token strings here are unsigned JWTs whose
# ``exp`` decodes cleanly — they are NOT real tokens.
def _b64u(s: str) -> str:
    import base64

    return base64.urlsafe_b64encode(s.encode()).rstrip(b"=").decode()


def _fake_jwt(exp_epoch: int) -> str:
    """Build a syntactically-valid unsigned JWT with the given ``exp``."""
    import json as _json

    header = _b64u(_json.dumps({"typ": "JWT", "alg": "HS256"}))
    payload = _b64u(_json.dumps({"exp": exp_epoch, "v": "test"}))
    return f"{header}.{payload}.signature"


SEARCH_START_RESPONSE: dict[str, Any] = {
    "srk": "5b7d2-srk-abc",
    "status": "IN_PROGRESS",
    "progress": 25,
    "countHotels": 10,
    "countOffers": 0,
    "tokens": {
        # progress + results are distinct JWTs — DZR consistently reads
        # these two keys (NOT `async`).
        "progress": _fake_jwt(1_900_000_000),
        "results": _fake_jwt(1_900_000_000),
    },
    "_links": {
        "self": {
            "href": "https://reseller.travelzone.app/reseller/api/hotels/v1/search/start"
        }
    },
}


PROGRESS_RESPONSE_DONE: dict[str, Any] = {
    "srk": "5b7d2-srk-abc",
    "status": "COMPLETED",
    "progress": 100,
    "countHotels": 42,
    "countOffers": 137,
    "tokens": {
        "progress": _fake_jwt(1_900_000_000),
    },
}


RESULTS_RESPONSE: dict[str, Any] = {
    "hotels": [SYNC_RESPONSE_WITH_OFFERS["hotels"][0]],
    "total": 1,
    "page": 1,
    "perPage": 20,
    "pageCount": 1,
}


OAUTH_TOKEN_RESPONSE: dict[str, Any] = {
    "access_token": "test-oauth-token",
    "token_type": "Bearer",
    "expires_in": 3600,
    "scope": "read:hotels-search",
}
