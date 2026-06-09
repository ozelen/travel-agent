"""Sync locations (airports, train stations, ports) into the catalog.

Locations depend on cities (``city_natural_key``). Replaces the prior
placeholder ``sync_airports`` — the real Mapping API exposes a single
``/locations`` collection covering airports + stations + ports, keyed
by ``type``.
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

from ingest.loaders import upsert_locations
from ingest.loaders.db import get_engine
from ingest.tasks._runner import run_sync


@shared_task(
    name="ingest.tasks.sync_locations.sync_locations",
    bind=True,
    acks_late=True,
    queue="ingest.locations",
)
def sync_locations(self, provider_name: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    engine = get_engine()
    return run_sync(
        self,
        provider_name=provider_name,
        concern="locations",
        fetch=lambda adapter: adapter.fetch_locations(),
        load=lambda records: upsert_locations(engine, records),
    )
