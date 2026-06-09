"""Sync regions from a provider into the catalog.

Regions are a sub-country geographic grouping (state/province-ish). The
IRIX probe currently returns an empty collection — the task is wired so
that as soon as IRIX starts populating it ingestion picks up
automatically.
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

from ingest.loaders import upsert_regions
from ingest.loaders.db import get_engine
from ingest.tasks._runner import run_sync


@shared_task(
    name="ingest.tasks.sync_regions.sync_regions",
    bind=True,
    acks_late=True,
    queue="ingest.regions",
)
def sync_regions(self, provider_name: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    engine = get_engine()
    return run_sync(
        self,
        provider_name=provider_name,
        concern="regions",
        fetch=lambda adapter: adapter.fetch_regions(),
        load=lambda records: upsert_regions(engine, records),
    )
