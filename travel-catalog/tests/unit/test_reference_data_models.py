"""Sanity tests for the reference-data ORM seam.

The loader writes these tables via raw SQL keyed by column name (see
``data-ingestion/src/ingest/loaders/upsert.py``). These tests stay in
the read-side of the seam — they exercise that the Django models
round-trip through the ORM and that the ``(provider, natural_key)``
unique constraint actually blocks dupes.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from django.db import IntegrityError

from travel_catalog.apps.reference_data.models import Country, Hotel


def _freshness(now: datetime) -> dict[str, str]:
    return {
        "source": "irix",
        "source_timestamp": now.isoformat(),
        "loaded_at": now.isoformat(),
        "expires_at": (now + timedelta(days=1)).isoformat(),
    }


@pytest.mark.django_db
def test_country_round_trips_through_orm():
    now = datetime.now(timezone.utc)
    country = Country.objects.create(
        provider="irix",
        natural_key="iso:TR",
        provider_id="TR",
        provider_url="https://example.test/irix/countries/TR",
        raw_payload_ref=None,
        iso="TR",
        name="Türkiye",
        services=["hotel", "flight"],
        freshness=_freshness(now),
        source_timestamp=now,
        expires_at=now + timedelta(days=1),
    )

    fetched = Country.objects.get(provider="irix", natural_key="iso:TR")
    assert fetched.pk == country.pk
    assert fetched.iso == "TR"
    assert fetched.name == "Türkiye"
    assert fetched.services == ["hotel", "flight"]
    assert fetched.freshness["source"] == "irix"
    # auto_now sets loaded_at on save
    assert fetched.loaded_at is not None


@pytest.mark.django_db
def test_country_unique_constraint_blocks_duplicate_provider_natural_key():
    now = datetime.now(timezone.utc)
    Country.objects.create(
        provider="irix",
        natural_key="iso:DE",
        iso="DE",
        name="Germany",
        freshness=_freshness(now),
        source_timestamp=now,
        expires_at=now + timedelta(days=1),
    )

    with pytest.raises(IntegrityError):
        Country.objects.create(
            provider="irix",
            natural_key="iso:DE",
            iso="DE",
            name="Deutschland",  # different display name still must collide
            freshness=_freshness(now),
            source_timestamp=now,
            expires_at=now + timedelta(days=1),
        )


@pytest.mark.django_db
def test_hotel_round_trips_with_nullable_fields():
    now = datetime.now(timezone.utc)
    hotel = Hotel.objects.create(
        provider="irix",
        natural_key="irix:hotel:12345",
        provider_id="12345",
        name="Lara Beach Resort",
        country_natural_key="iso:TR",
        city_natural_key="irix:city:antalya",
        address=None,
        telephone=None,
        email=None,
        hotel_class=5,
        latitude=36.85,
        longitude=30.78,
        recommended=True,
        special_deal=False,
        freshness=_freshness(now),
        source_timestamp=now,
        expires_at=now + timedelta(days=1),
    )

    fetched = Hotel.objects.get(pk=hotel.pk)
    assert fetched.name == "Lara Beach Resort"
    assert fetched.hotel_class == 5
    assert fetched.recommended is True
    assert fetched.special_deal is False
    assert fetched.address is None
