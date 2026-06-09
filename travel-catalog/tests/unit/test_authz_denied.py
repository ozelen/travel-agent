"""Authz denied path — flip the backend to DenyAll and assert the dispatcher
returns the documented `denied` envelope (status=403, error.code=AUTH_DENIED),
and that an audit row is written.
"""

from __future__ import annotations

import json

import pytest
from django.test import Client, override_settings

from travel_catalog.apps.core.models import AuditLogEntry


@pytest.mark.django_db
@override_settings(AUTHZ_BACKEND="deny")
def test_search_hotels_denied_returns_403_and_audits():
    client = Client()
    body = {
        "request_id": "req_test_denied",
        "conversation_id": "conv_test",
        "turn_id": "turn_001",
        "tool_call_id": "tc_test_denied",
        "audit_id": "aud_test_denied",
        "auth": {
            "principal_kind": "service",
            "principal_id": "svc_agent_api",
            "scopes": ["catalog.read"],
        },
        "args": {
            "destination_catalog_ref": "loc_antalya_lara",
            "check_in": "2026-08-12",
            "check_out": "2026-08-22",
            "travelers_count": 3,
            "must_be_refundable": True,
        },
    }
    response = client.post(
        "/mcp/tools/search_hotels",
        data=json.dumps(body),
        content_type="application/json",
    )
    assert response.status_code == 403
    payload = response.json()
    assert payload["status"] == "denied"
    assert payload["error"]["code"] == "AUTH_DENIED"
    assert payload["audit_id"] == "aud_test_denied"

    audit = AuditLogEntry.objects.get(audit_id="aud_test_denied")
    assert audit.status == AuditLogEntry.Status.DENIED
    assert audit.tool_name == "catalog.search_hotels"
    assert audit.principal_id == "svc_agent_api"
    # Audit args must round-trip; raw payload pointers are never stored here.
    assert audit.args["destination_catalog_ref"] == "loc_antalya_lara"
