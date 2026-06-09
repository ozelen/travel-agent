"""Sync languages from a provider into the catalog.

Reference data — used to drive provider-side localization (descriptions,
amenity names). No FK dependencies. Very stable; weekly cadence.
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

from ingest.loaders import upsert_languages
from ingest.loaders.db import get_engine
from ingest.tasks._runner import run_sync


@shared_task(
    name="ingest.tasks.sync_languages.sync_languages",
    bind=True,
    acks_late=True,
    queue="ingest.languages",
)
def sync_languages(self, provider_name: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    engine = get_engine()
    return run_sync(
        self,
        provider_name=provider_name,
        concern="languages",
        fetch=lambda adapter: adapter.fetch_languages(),
        load=lambda records: upsert_languages(engine, records),
    )
