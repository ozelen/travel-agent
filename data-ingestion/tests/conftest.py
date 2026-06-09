"""Shared test fixtures."""

from __future__ import annotations

import os
from pathlib import Path

# Force test-friendly defaults BEFORE settings caches kick in.
os.environ.setdefault("INGEST_BROKER_URL", "memory://")
os.environ.setdefault("INGEST_RESULT_BACKEND", "cache+memory://")
os.environ.setdefault(
    "INGEST_CATALOG_DATABASE_URL",
    "postgresql+psycopg://app:app@localhost:5432/catalog_db_test",
)
os.environ.setdefault("INGEST_LOG_LEVEL", "WARNING")
os.environ.setdefault("IRIX_BASE_URL", "http://fake-irix.test")
os.environ.setdefault("IRIX_TOKEN_URL", "http://fake-irix.test/oauth/token")

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = ROOT.parent / "infra" / "docker" / "fake-irix" / "fixtures"
