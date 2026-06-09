"""Tests for ``travel_catalog.integrations.irix.normalize``.

The normalize layer is the boundary between IRIX-shaped pydantic models
and the provider-neutral ``NormalizedOffer`` dataclass. Coverage targets:

* All :class:`NormalizedOffer` fields populated for a happy-path row.
* ``provider_meta_raw`` carries supplier + srk + freshness so the MCP
  layer's strip pass has something to strip.
* Hotels with zero offers normalize to ``None`` (caller buckets those).
* The hot-path doesn't crash on minimal hotel rows (missing details,
  missing geo, empty board basis).
"""

from __future__ import annotations

import copy
import json

from travel_catalog.integrations.irix.models_irix import (
    IrixHotelWithOffers,
    IrixSearchSyncResponse,
)
from travel_catalog.integrations.irix.normalize import (
    PROVIDER_NAME,
    normalize_offer,
)

from .fixtures import SYNC_RESPONSE_WITH_OFFERS


def _first_hotel() -> IrixHotelWithOffers:
    """Validate the fixture through the pydantic model the way prod does."""

    parsed = IrixSearchSyncResponse.model_validate(SYNC_RESPONSE_WITH_OFFERS)
    return parsed.hotels[0]


def _empty_hotel() -> IrixHotelWithOffers:
    parsed = IrixSearchSyncResponse.model_validate(SYNC_RESPONSE_WITH_OFFERS)
    return parsed.hotels[1]


def test_normalize_offer_happy_path_populates_all_fields():
    hotel = _first_hotel()
    offer = normalize_offer(hotel, srk="srk-test-1")

    assert offer is not None
    assert offer.hotel_provider_id == "985697"
    assert offer.hotel_natural_key == "irix:hotel:985697"
    assert offer.name == "Hotel Eos"
    assert offer.stars == 4
    assert offer.address == "Sos. Pantelimon 14, sector 2"
    assert offer.latitude == 44.4468
    assert offer.longitude == 26.1338
    assert offer.min_price_value == 125.5
    assert offer.currency == "USD"
    assert offer.board_basis == ["RO", "BB"]
    assert offer.refundable is True
    assert offer.package_token == "PKG.TOKEN.A"
    # rate_tags = dedup(hotel.rateTags + offer.rateTags)
    assert offer.rate_tags == ["package", "negotiated"]


def test_normalize_offer_room_mix_carries_occupancy_and_price():
    hotel = _first_hotel()
    offer = normalize_offer(hotel, srk="srk-test-1")

    assert offer is not None
    assert offer.room_mix == [
        {
            "code": "0",
            "type": "BB",
            "adults": 2,
            "children": 0,
            "price": 125.5,
        }
    ]


def test_normalize_offer_provider_meta_raw_carries_secrets():
    """provider_meta_raw must include the supplier + srk; MCP layer strips."""

    hotel = _first_hotel()
    offer = normalize_offer(hotel, srk="srk-test-1")

    assert offer is not None
    meta = offer.provider_meta_raw
    assert meta["provider"] == PROVIDER_NAME
    assert meta["srk"] == "srk-test-1"
    assert meta["supplier"] == {"code": "expediarapid", "alias": "Expedia Rapid"}
    assert "freshness" in meta
    assert set(meta["freshness"]) == {
        "source",
        "source_timestamp",
        "loaded_at",
        "expires_at",
    }
    assert meta["raw"]["hotel_index"] == 985697
    assert meta["raw"]["offer_id"] == "off-1"
    # The whole envelope must be JSON-serializable (the MCP layer
    # eventually emits this through a JSON tool response).
    json.dumps(meta)


def test_normalize_offer_empty_offers_returns_none():
    """A hotel with `offers: []` normalizes to None — caller buckets it."""

    assert normalize_offer(_empty_hotel(), srk="srk-test-1") is None


def test_normalize_offer_falls_back_when_details_missing():
    """Minimal hotel row: header-level fields only, no `details` block."""

    raw = copy.deepcopy(SYNC_RESPONSE_WITH_OFFERS["hotels"][0])
    del raw["details"]
    raw["geolocation"] = None  # also drop geo
    hotel = IrixHotelWithOffers.model_validate(raw)

    offer = normalize_offer(hotel, srk="srk-test-2")
    assert offer is not None
    assert offer.name == "Hotel Eos"
    assert offer.address == "Sos. Pantelimon 14, sector 2"
    assert offer.latitude is None
    assert offer.longitude is None


def test_normalize_offer_html_decoded_name():
    """HTML-encoded supplier names round-trip cleanly."""

    raw = copy.deepcopy(SYNC_RESPONSE_WITH_OFFERS["hotels"][0])
    raw["name"] = "&#039;ROYAL&#039; PALACE"
    raw["details"]["name"] = "&#039;ROYAL&#039; PALACE"
    hotel = IrixHotelWithOffers.model_validate(raw)
    offer = normalize_offer(hotel, srk="srk-test-3")
    assert offer is not None
    assert offer.name == "'ROYAL' PALACE"


def test_normalize_offer_refundable_defaults_true_when_breakdown_absent():
    """When IRIX omits nonRefundable, treat as refundable — no false negative."""

    raw = copy.deepcopy(SYNC_RESPONSE_WITH_OFFERS["hotels"][0])
    raw.pop("nonRefundable", None)
    hotel = IrixHotelWithOffers.model_validate(raw)
    offer = normalize_offer(hotel, srk="srk-test-4")
    assert offer is not None
    assert offer.refundable is True
