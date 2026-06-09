"""Integration-test fixtures.

These tests require a running Postgres and Redis; they are skipped when
``AGENT_API_DATABASE_URL`` / ``AGENT_API_REDIS_URL`` are not reachable.
Wiring lands in TA-009.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _skip_when_no_infra() -> None:
    pytest.skip("integration infra wiring lands in TA-009 / TA-013")
