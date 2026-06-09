"""GET /healthz returns 200 with the service identity. No DB required."""

from __future__ import annotations

import pytest
from django.test import Client


@pytest.mark.django_db
def test_healthz_returns_ok():
    client = Client()
    response = client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "travel-catalog"


@pytest.mark.django_db
def test_readyz_returns_ok_when_db_reachable():
    client = Client()
    response = client.get("/readyz")
    # In the test runner SQLite is reachable; in prod-shape the same code
    # path exercises Postgres reachability.
    assert response.status_code == 200
    body = response.json()
    assert body["checks"]["database"] == "ok"
