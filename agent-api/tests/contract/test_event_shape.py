"""Contract test — fixtures we emit must satisfy ``conversation_event.v1``.

Validates the TA-002 valid fixture plus the heartbeat payload the SSE
endpoint emits today. Failing this test means our wire shape drifted
from the contract.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from agent_api.api.sse import _heartbeat_event
from tests.conftest import CONTRACTS_DIR


@pytest.mark.contract
def test_ta002_fixture_validates(
    conversation_event_validator: Draft202012Validator,
) -> None:
    """The canonical TA-002 fixture must validate against the schema."""

    fixture_path: Path = CONTRACTS_DIR / "examples" / "valid" / "conversation_event.json"
    payload = json.loads(fixture_path.read_text())
    conversation_event_validator.validate(payload)


@pytest.mark.contract
def test_sse_heartbeat_matches_event_shape(
    conversation_event_validator: Draft202012Validator,
) -> None:
    """The heartbeat we emit on /stream must validate against the contract."""

    payload = _heartbeat_event("conv_test")
    conversation_event_validator.validate(payload)
