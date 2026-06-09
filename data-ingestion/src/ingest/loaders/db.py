"""SQLAlchemy engine factory for the catalog DB.

Engines are cached per ``database_url`` so tests can override the URL
without leaking pooled connections between cases.
"""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import Engine, create_engine

from ingest.settings import get_settings


@lru_cache(maxsize=8)
def _make_engine(database_url: str) -> Engine:
    return create_engine(
        database_url,
        pool_pre_ping=True,
        future=True,
    )


def get_engine() -> Engine:
    """Engine pointed at ``INGEST_CATALOG_DATABASE_URL``."""

    return _make_engine(get_settings().catalog_database_url)


def reset_engine_cache() -> None:
    """Clear cached engines — primarily for tests."""

    _make_engine.cache_clear()
