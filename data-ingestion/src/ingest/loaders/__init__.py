"""SQLAlchemy upserters keyed by normalized natural keys.

Concerns:

* :mod:`ingest.loaders.db` — engine + session factory.
* :mod:`ingest.loaders.upsert` — concrete per-concern upserts; idempotent
  on ``(provider, natural_key)``.

The loader layer is the ONLY part of ingestion that touches ``catalog_db``.
"""

from __future__ import annotations

from ingest.loaders.upsert import (
    upsert_airlines,
    upsert_cities,
    upsert_countries,
    upsert_hotels,
    upsert_languages,
    upsert_locations,
    upsert_nationalities,
    upsert_regions,
)

__all__ = [
    "upsert_airlines",
    "upsert_cities",
    "upsert_countries",
    "upsert_hotels",
    "upsert_languages",
    "upsert_locations",
    "upsert_nationalities",
    "upsert_regions",
]
