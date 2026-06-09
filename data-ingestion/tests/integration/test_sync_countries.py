"""Integration: IRIX adapter → normalize → upsert → idempotency.

Why not run against the fake-irix container? It's launched by the TA-009
docker-compose lane that this repo's unit suite must not depend on. We
get equivalent end-to-end coverage by mocking the IRIX endpoints with
``respx`` using the SAME HAL fixtures the fake-irix server serves, then
upserting into a SQLite stand-in for the catalog DB. The real-Postgres
test runs in the compose CI lane.

This test guards three properties:

1. The adapter's fetch / normalize pipeline produces the expected rows
   from a HAL-paginated countries collection.
2. The loader is idempotent on ``(provider, natural_key)``.
3. Mappings tasks (cities, locations, airlines, hotels) all stream
   through normalize without raising.
"""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from sqlalchemy import create_engine, text

from ingest.providers.irix.adapter import IrixAdapter
from ingest.providers.irix.client import IrixClient
from ingest.settings import IrixSettings
from tests.conftest import FIXTURES_DIR

BASE = "http://fake-irix.test"


def _settings() -> IrixSettings:
    return IrixSettings(
        base_url=BASE,
        token_url=f"{BASE}/oauth/token",
        client_id="cid",
        client_secret="secret",
        scopes="read:mapping",
        request_timeout_seconds=2.0,
    )


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / f"{name}.json").read_text())


def _mount_routes() -> None:
    """Mount OAuth + every Mapping endpoint we exercise."""

    respx.post(f"{BASE}/oauth/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "fake-token",
                "token_type": "Bearer",
                "expires_in": 3600,
            },
        )
    )
    for name in (
        "countries",
        "nationalities",
        "cities",
        "locations",
        "regions",
        "airlines",
        "hotels",
    ):
        respx.get(f"{BASE}/mapping/v1/{name}").mock(
            return_value=httpx.Response(200, json=_load_fixture(name))
        )
    respx.get(f"{BASE}/mapping/v1/languages").mock(
        return_value=httpx.Response(200, json=_load_fixture("languages"))
    )


def _sqlite_engine():  # type: ignore[no-untyped-def]
    """SQLite stand-in for catalog_db — schema mirrors the loader's columns."""

    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE catalog_countries (
                    provider TEXT NOT NULL,
                    natural_key TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    provider_url TEXT,
                    raw_payload_ref TEXT,
                    iso TEXT NOT NULL,
                    name TEXT NOT NULL,
                    services TEXT NOT NULL,
                    freshness TEXT NOT NULL,
                    source_timestamp TIMESTAMP NOT NULL,
                    loaded_at TIMESTAMP NOT NULL,
                    expires_at TIMESTAMP NOT NULL,
                    PRIMARY KEY (provider, natural_key)
                )
                """
            )
        )
    return engine


def _sqlite_upsert_countries(engine, records):  # type: ignore[no-untyped-def]
    """SQLite-flavoured upsert mirroring loaders/upsert.upsert_countries."""

    rows = []
    for r in records:
        rows.append(
            {
                "provider": r.provider_meta.provider,
                "natural_key": r.natural_key,
                "provider_id": r.provider_meta.provider_id,
                "provider_url": r.provider_meta.provider_url,
                "raw_payload_ref": r.provider_meta.raw_payload_ref,
                "iso": r.iso,
                "name": r.name,
                "services": json.dumps(r.services),
                "freshness": json.dumps(r.freshness.model_dump(mode="json")),
                "source_timestamp": r.freshness.source_timestamp,
                "loaded_at": r.freshness.loaded_at,
                "expires_at": r.freshness.expires_at,
            }
        )
    sql = text(
        """
        INSERT INTO catalog_countries
            (provider, natural_key, provider_id, provider_url, raw_payload_ref,
             iso, name, services,
             freshness, source_timestamp, loaded_at, expires_at)
        VALUES
            (:provider, :natural_key, :provider_id, :provider_url, :raw_payload_ref,
             :iso, :name, :services,
             :freshness, :source_timestamp, :loaded_at, :expires_at)
        ON CONFLICT (provider, natural_key) DO UPDATE SET
            provider_id = excluded.provider_id,
            provider_url = excluded.provider_url,
            raw_payload_ref = excluded.raw_payload_ref,
            iso = excluded.iso,
            name = excluded.name,
            services = excluded.services,
            freshness = excluded.freshness,
            source_timestamp = excluded.source_timestamp,
            loaded_at = excluded.loaded_at,
            expires_at = excluded.expires_at
        """
    )
    with engine.begin() as conn:
        conn.execute(sql, rows)
    return len(rows)


@pytest.fixture
def adapter() -> IrixAdapter:
    return IrixAdapter(client=IrixClient(_settings()))


@respx.mock
def test_sync_countries_loads_five_rows(adapter: IrixAdapter) -> None:
    _mount_routes()
    engine = _sqlite_engine()

    records = list(adapter.fetch_countries())
    written = _sqlite_upsert_countries(engine, records)
    assert written == 5

    with engine.begin() as conn:
        count = conn.execute(
            text("SELECT COUNT(*) FROM catalog_countries WHERE provider = 'irix'")
        ).scalar_one()
    assert count == 5


@respx.mock
def test_sync_countries_is_idempotent(adapter: IrixAdapter) -> None:
    _mount_routes()
    engine = _sqlite_engine()

    for _ in range(2):
        records = list(adapter.fetch_countries())
        _sqlite_upsert_countries(engine, records)

    with engine.begin() as conn:
        count = conn.execute(
            text("SELECT COUNT(*) FROM catalog_countries WHERE provider = 'irix'")
        ).scalar_one()
    assert count == 5, "re-running the sync must not duplicate rows"


@respx.mock
def test_every_concern_streams_through_normalize(adapter: IrixAdapter) -> None:
    """Smoke: every adapter ``fetch_*`` produces normalized records."""

    _mount_routes()

    countries = list(adapter.fetch_countries())
    nationalities = list(adapter.fetch_nationalities())
    languages = list(adapter.fetch_languages())
    cities = list(adapter.fetch_cities())
    locations = list(adapter.fetch_locations())
    regions = list(adapter.fetch_regions())
    airlines = list(adapter.fetch_airlines())
    hotels = list(adapter.fetch_hotels())

    assert len(countries) == 5
    assert len(nationalities) == 5
    assert len(languages) == 3
    assert len(cities) == 5
    assert len(locations) == 5
    assert regions == []  # Probe sample is empty.
    assert len(airlines) == 5
    assert len(hotels) == 5

    # Every record must carry the freshness envelope.
    for r in countries + cities + hotels:
        assert r.freshness.source == "irix"
        assert r.freshness.expires_at > r.freshness.loaded_at


@respx.mock
def test_hotel_country_fk_uses_iso_when_present(adapter: IrixAdapter) -> None:
    _mount_routes()
    hotels = list(adapter.fetch_hotels())
    # The first hotel in the probe is in Iraq (ISO IQ).
    assert any(h.country_natural_key == "iso:IQ" for h in hotels)
