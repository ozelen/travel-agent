"""Health endpoint smoke test — proves the app boots and routes resolve."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.mark.unit
def test_healthz_returns_service_metadata(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "agent-api"
    assert body["env"] == "local"
    assert "version" in body
    assert "timestamp" in body


@pytest.mark.unit
def test_readyz_lists_three_components(client: TestClient) -> None:
    response = client.get("/readyz")
    assert response.status_code == 200
    body = response.json()
    component_names = {c["name"] for c in body["components"]}
    assert component_names == {"database", "redis", "catalog_mcp"}
    # Probes are stubbed — verify they explicitly say so rather than
    # silently report "ok".
    assert body["status"] == "unknown"
    for component in body["components"]:
        assert component["status"] == "unknown"


@pytest.mark.unit
def test_app_exposes_expected_routes() -> None:
    """Quick belt-and-suspenders check that all routers are mounted."""

    from agent_api.app import app

    paths = {getattr(r, "path", None) for r in app.routes}
    assert "/healthz" in paths
    assert "/readyz" in paths
    assert "/conversations" in paths
    assert "/conversations/{conversation_id}" in paths
    assert "/conversations/{conversation_id}/messages" in paths
    assert "/conversations/{conversation_id}/stream" in paths
