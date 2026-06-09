"""Normalized models + per-concern normalize functions.

The models mirror the TA-002 catalog contracts (see
``docs/contracts/pydantic/catalog.py``) but expose only the catalog-load
surface used by ingestion. Provider-shaped fields never appear here.
"""

from __future__ import annotations

from ingest.normalize.models import (
    NormalizedAirline,
    NormalizedCity,
    NormalizedCountry,
    NormalizedHotel,
    NormalizedLanguage,
    NormalizedLocation,
    NormalizedNationality,
    NormalizedRecord,
    NormalizedRegion,
    ProviderMeta,
)

__all__ = [
    "NormalizedAirline",
    "NormalizedCity",
    "NormalizedCountry",
    "NormalizedHotel",
    "NormalizedLanguage",
    "NormalizedLocation",
    "NormalizedNationality",
    "NormalizedRecord",
    "NormalizedRegion",
    "ProviderMeta",
]
