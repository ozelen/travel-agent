"""Contract-test fixtures.

Loads JSON Schemas from ``docs/contracts/json-schema/`` via a
``referencing`` registry so cross-file ``$ref`` resolves.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from tests.conftest import CONTRACTS_DIR


@pytest.fixture(scope="session")
def json_schema_dir() -> Path:
    return CONTRACTS_DIR / "json-schema"


def _strip_id(contents: dict[str, Any]) -> dict[str, Any]:
    """Drop ``$id`` so the resource is identified by the URI we register it
    under. Without this, ``referencing`` keys resources by their ``$id``
    (``https://travel-agent.ozelen.dev/...``) while the cross-refs use the
    simple file name (``observability.json#/$defs/TokenUsage``), and the
    lookup fails.
    """

    stripped = {k: v for k, v in contents.items() if k != "$id"}
    return stripped


@pytest.fixture(scope="session")
def schema_registry(json_schema_dir: Path) -> Registry:
    """Registry that resolves the relative ``$ref`` strings used in the
    contracts (e.g. ``observability.json#/$defs/TokenUsage``).
    """

    resources = []
    for path in json_schema_dir.glob("*.json"):
        contents = _strip_id(json.loads(path.read_text()))
        resources.append(
            (path.name, Resource.from_contents(contents, default_specification=DRAFT202012))
        )
    return Registry().with_resources(resources)


@pytest.fixture(scope="session")
def conversation_event_schema(json_schema_dir: Path) -> dict[str, Any]:
    return _strip_id(json.loads((json_schema_dir / "conversation_event.json").read_text()))


@pytest.fixture
def conversation_event_validator(
    conversation_event_schema: dict[str, Any], schema_registry: Registry
) -> Draft202012Validator:
    return Draft202012Validator(conversation_event_schema, registry=schema_registry)
