"""Sync countries from a provider into the catalog.

Countries are the root of the geo FK hierarchy — they MUST be loaded
before cities, locations, regions, and hotels. The beat schedule
sequences this concern earliest each day.
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

from ingest.loaders import upsert_countries
from ingest.loaders.db import get_engine
from ingest.tasks._runner import run_sync


@shared_task(
    name="ingest.tasks.sync_countries.sync_countries",
    bind=True,
    acks_late=True,
    queue="ingest.countries",
)
def sync_countries(self, provider_name: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    engine = get_engine()
    return run_sync(
        self,
        provider_name=provider_name,
        concern="countries",
        fetch=lambda adapter: adapter.fetch_countries(),
        load=lambda records: upsert_countries(engine, records),
    )
