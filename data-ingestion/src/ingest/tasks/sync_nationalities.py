"""Sync nationalities from a provider into the catalog.

Reference data — used by Hotels / Flights booking workflows (passenger
nationality affects pricing + visa rules). No FK dependencies.
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

from ingest.loaders import upsert_nationalities
from ingest.loaders.db import get_engine
from ingest.tasks._runner import run_sync


@shared_task(
    name="ingest.tasks.sync_nationalities.sync_nationalities",
    bind=True,
    acks_late=True,
    queue="ingest.nationalities",
)
def sync_nationalities(self, provider_name: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    engine = get_engine()
    return run_sync(
        self,
        provider_name=provider_name,
        concern="nationalities",
        fetch=lambda adapter: adapter.fetch_nationalities(),
        load=lambda records: upsert_nationalities(engine, records),
    )
