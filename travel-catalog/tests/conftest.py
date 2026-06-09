"""Pytest config — wire `src/` onto sys.path and provide repo-root locator."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

TRAVEL_CATALOG_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = TRAVEL_CATALOG_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Absolute path to the travel-agent monorepo root.

    Used by contract tests to locate `docs/contracts/json-schema/*.json`.
    """
    # travel-catalog/ lives directly under the monorepo root.
    return TRAVEL_CATALOG_DIR.parent


@pytest.fixture(scope="session")
def contracts_dir(repo_root: Path) -> Path:
    return repo_root / "docs" / "contracts"
