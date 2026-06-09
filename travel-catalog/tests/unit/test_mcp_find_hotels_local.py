"""Unit tests for ``catalog.find_hotels_local``.

Exercises the cold-lookup path end-to-end:
  * destination filtering for accommodation / city / geofence
  * stars (min_class / max_class) filtering
  * pagination + ``has_more``
  * graceful empty ``facility_summary`` / ``category_summary`` until
    TA-017 adds the join tables
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from django.test import Client

from travel_catalog.apps.reference_data.models import Hotel


def _fresh_envelope(now: datetime) -> dict[str, str]:
    return {
        "source": "irix",
        "source_timestamp": now.isoformat(),
        "loaded_at": now.isoformat(),
        "expires_at": (now + timedelta(days=1)).isoformat(),
    }


def _make_hotel(
    *,
    natural_key: str,
    name: str,
    city: str = "irix:city:101",
    country: str = "iso:TR",
    hotel_class: int | None = 5,
    latitude: float | None = 36.85,
    longitude: float | None = 30.78,
) -> Hotel:
    now = datetime.now(timezone.utc)
    return Hotel.objects.create(
        provider="irix",
        natural_key=natural_key,
        provider_id=natural_key.split(":")[-1],
        name=name,
        country_natural_key=country,
        city_natural_key=city,
        hotel_class=hotel_class,
        latitude=latitude,
        longitude=longitude,
        freshness=_fresh_envelope(now),
        source_timestamp=now,
        expires_at=now + timedelta(days=1),
    )


def _post(client: Client, args: dict) -> dict:
    body = {
        "request_id": "req_find_hotels",
        "auth": {
            "principal_kind": "service",
            "principal_id": "svc_test",
            "scopes": ["catalog.read"],
        },
        "args": args,
    }
    resp = client.post(
        "/mcp/tools/find_hotels_local",
        data=json.dumps(body),
        content_type="application/json",
    )
    assert resp.status_code == 200, resp.content
    payload = resp.json()
    assert payload["status"] == "succeeded", payload
    return payload["result"]


@pytest.mark.django_db
def test_find_hotels_local_by_accommodation_list_returns_only_requested():
    _make_hotel(natural_key="irix:hotel:1001", name="Lara Beach Resort")
    _make_hotel(natural_key="irix:hotel:1002", name="Side Star Elegance")
    _make_hotel(natural_key="irix:hotel:1003", name="Belek Bay Hotel")

    client = Client()
    result = _post(
        client,
        {
            "destination": {
                "accommodation": ["irix:hotel:1001", "irix:hotel:1003"]
            },
        },
    )
    keys = {c["hotel_natural_key"] for c in result["candidates"]}
    assert keys == {"irix:hotel:1001", "irix:hotel:1003"}
    assert result["total"] == 2
    assert result["has_more"] is False
    for c in result["candidates"]:
        assert c["facility_summary"] == []
        assert c["category_summary"] == []
        assert c["distance_km"] is None


@pytest.mark.django_db
def test_find_hotels_local_by_city_filters_other_cities_out():
    _make_hotel(natural_key="irix:hotel:2001", name="Antalya One", city="irix:city:101")
    _make_hotel(natural_key="irix:hotel:2002", name="Bodrum One", city="irix:city:202")

    client = Client()
    result = _post(
        client,
        {"destination": {"city": {"natural_key": "irix:city:101"}}},
    )
    keys = {c["hotel_natural_key"] for c in result["candidates"]}
    assert keys == {"irix:hotel:2001"}


@pytest.mark.django_db
def test_find_hotels_local_geofence_filters_by_radius_and_ranks_by_distance():
    # Center: Antalya
    center_lat, center_lon = 36.8841, 30.7056
    _make_hotel(
        natural_key="irix:hotel:3001",
        name="On Center",
        latitude=center_lat,
        longitude=center_lon,
    )
    # ~3km away — close
    _make_hotel(
        natural_key="irix:hotel:3002",
        name="Close By",
        latitude=center_lat + 0.027,
        longitude=center_lon,
    )
    # ~200km away — outside 50km radius
    _make_hotel(
        natural_key="irix:hotel:3003",
        name="Far Away",
        latitude=center_lat + 1.8,
        longitude=center_lon,
    )

    client = Client()
    result = _post(
        client,
        {
            "destination": {
                "geofence": {
                    "latitude": center_lat,
                    "longitude": center_lon,
                    "radius_km": 50,
                }
            }
        },
    )
    keys = [c["hotel_natural_key"] for c in result["candidates"]]
    assert keys[0] == "irix:hotel:3001"  # on center, distance 0
    assert "irix:hotel:3002" in keys
    assert "irix:hotel:3003" not in keys
    # distance_km present and monotonically non-decreasing
    distances = [c["distance_km"] for c in result["candidates"]]
    assert distances == sorted(distances)


@pytest.mark.django_db
def test_find_hotels_local_filters_by_class_range():
    _make_hotel(natural_key="irix:hotel:4001", name="3 Star", hotel_class=3)
    _make_hotel(natural_key="irix:hotel:4002", name="4 Star", hotel_class=4)
    _make_hotel(natural_key="irix:hotel:4003", name="5 Star", hotel_class=5)

    client = Client()
    result = _post(
        client,
        {
            "destination": {"city": {"natural_key": "irix:city:101"}},
            "min_class": 4,
            "max_class": 5,
        },
    )
    keys = {c["hotel_natural_key"] for c in result["candidates"]}
    assert keys == {"irix:hotel:4002", "irix:hotel:4003"}


@pytest.mark.django_db
def test_find_hotels_local_paginates_with_has_more_flag():
    for i in range(7):
        _make_hotel(natural_key=f"irix:hotel:500{i}", name=f"Hotel {i}")

    client = Client()
    page_one = _post(
        client,
        {
            "destination": {"city": {"natural_key": "irix:city:101"}},
            "page": 1,
            "page_size": 3,
        },
    )
    assert len(page_one["candidates"]) == 3
    assert page_one["total"] == 7
    assert page_one["has_more"] is True

    page_three = _post(
        client,
        {
            "destination": {"city": {"natural_key": "irix:city:101"}},
            "page": 3,
            "page_size": 3,
        },
    )
    assert len(page_three["candidates"]) == 1
    assert page_three["has_more"] is False
