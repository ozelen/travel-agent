"""E2E fixtures — full mocked-stack conversation flow.

Skipped until TA-013 / TA-015 ship the conversation harness.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _skip_e2e() -> None:
    pytest.skip("e2e harness lands in TA-013 / TA-015")
