"""Root pytest fixtures.

Per-layer conftest files override / extend these — see
``tests/unit/conftest.py`` and ``tests/contract/conftest.py``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
"""Absolute path to the ``travel-agent/`` monorepo root."""


CONTRACTS_DIR = REPO_ROOT / "docs" / "contracts"
"""TA-002 contracts location — the test treats these as the source of truth."""


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Force deterministic settings for every test.

    Real env vars (``AGENT_API_*``) on the developer's machine are
    cleared so tests don't see a live DB URL or LLM key.
    """

    for key in list(os.environ):
        if key.startswith("AGENT_API_") or key.startswith("CATALOG_MCP_"):
            monkeypatch.delenv(key, raising=False)

    monkeypatch.setenv("AGENT_API_ENV", "local")
    monkeypatch.setenv("AGENT_API_LLM_PROVIDER", "mock")
    monkeypatch.setenv("AGENT_API_LOG_LEVEL", "WARNING")

    # Reset the lru_cached settings accessors so the new env is picked up.
    from agent_api.config import get_catalog_mcp_settings, get_settings

    get_settings.cache_clear()
    get_catalog_mcp_settings.cache_clear()

    yield

    get_settings.cache_clear()
    get_catalog_mcp_settings.cache_clear()
