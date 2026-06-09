"""Sync cities from a provider into the catalog.

Cities depend on countries — countries MUST be loaded first or the
FK ``country_natural_key`` will dangle. The beat schedule sequences
countries → cities daily.
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

from ingest.loaders import upsert_cities
from ingest.loaders.db import get_engine
from ingest.tasks._runner import run_sync


@shared_task(
    name="ingest.tasks.sync_cities.sync_cities",
    bind=True,
    acks_late=True,
    queue="ingest.cities",
)
def sync_cities(self, provider_name: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    engine = get_engine()
    return run_sync(
        self,
        provider_name=provider_name,
        concern="cities",
        fetch=lambda adapter: adapter.fetch_cities(),
        load=lambda records: upsert_cities(engine, records),
    )
