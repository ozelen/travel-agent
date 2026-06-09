"""Unit-test fixtures — no I/O, no external deps."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client() -> TestClient:
    """Boots the FastAPI app with default (mock) settings."""

    from agent_api.app import create_app

    return TestClient(create_app())
