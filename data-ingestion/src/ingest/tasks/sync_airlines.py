"""Sync airlines from a provider into the catalog.

Keyed by IATA 2-char code (``iata:<code>``) — provider-agnostic so the
loader will dedupe across providers once a second one arrives.

Note: there is NO ``sync_airports`` task. The real IRIX Mapping API
exposes airports under the unified ``/locations`` collection (typed by
``type``). See :mod:`ingest.tasks.sync_locations`.

Note: there is NO ``sync_prices`` task. Indicative pricing is no longer
ingested — live quotes live behind the Catalog MCP tool surface
(TA-007); pre-ingesting prices would always lag reality.
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

from ingest.loaders import upsert_airlines
from ingest.loaders.db import get_engine
from ingest.tasks._runner import run_sync


@shared_task(
    name="ingest.tasks.sync_airlines.sync_airlines",
    bind=True,
    acks_late=True,
    queue="ingest.airlines",
)
def sync_airlines(self, provider_name: str) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    engine = get_engine()
    return run_sync(
        self,
        provider_name=provider_name,
        concern="airlines",
        fetch=lambda adapter: adapter.fetch_airlines(),
        load=lambda records: upsert_airlines(engine, records),
    )
