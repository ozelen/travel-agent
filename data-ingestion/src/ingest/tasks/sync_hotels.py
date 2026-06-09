"""Sync hotels (master list only) from a provider into the catalog.

Hotel details — long descriptions, structured facilities, image gallery —
are NOT part of this task. The master list captures the searchable
attributes (name, location, stars, contact); detail fan-out is deferred
to a follow-up ticket (TODO: TA-? — per-hotel detail fetch + Archive
bulk-export strategy).
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

from ingest.loaders import upsert_hotels
from ingest.loaders.db import get_engine
from ingest.tasks._runner import run_sync


@shared_task(
    name="ingest.tasks.sync_hotels.sync_hotels",
    bind=True,
    acks_late=True,
    queue="ingest.hotels",
)
def sync_hotels(self, provider_name: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    engine = get_engine()
    return run_sync(
        self,
        provider_name=provider_name,
        concern="hotels",
        fetch=lambda adapter: adapter.fetch_hotels(),
        load=lambda records: upsert_hotels(engine, records),
    )
