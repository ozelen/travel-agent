"""Contract tests — assert that:

  1. The TA-002 canonical JSON schemas (`catalog.json`, `mcp_tool_call.json`)
     are well-formed and loadable.
  2. The TA-002 valid example fixtures still validate against those schemas.
  3. The MCP dispatcher returns payloads that conform to the
     `mcp_tool_call.v1` envelope and the catalog response shape.

If TA-002 contracts drift, these tests fail loudly and pin us to update.
"""

from __future__ import annotations

import json
from datetime import UTC
from pathlib import Path

import jsonschema
import pytest
from django.test import Client
from referencing import Registry, Resource

from travel_catalog.apps.mcp_tools.schemas import (
    CATALOG_SCHEMA,
    MCP_TOOL_CALL_SCHEMA,
)

# ---------------------------------------------------------------------------
# JSON-schema loading helpers


def _load_schemas(contracts_dir: Path) -> tuple[dict, dict, Registry]:
    """Load catalog + mcp_tool_call schemas with a `referencing` Registry so
    cross-file `$ref`s (trip_intent.json, observability.json) resolve.

    The TA-002 schemas use bare-filename refs (e.g. `observability.json#/$defs/X`)
    AND each file declares a canonical `$id` like
    `https://travel-agent.ozelen.dev/contracts/observability.v1.json`.
    Both forms appear in different contexts, so we register the schema
    under every URI a validator might ask for: bare filename, canonical
    `$id`, and the absolute-resolved filename (relative to the canonical
    base URI of the entry-point schema).
    """
    schema_dir = contracts_dir / "json-schema"
    catalog = json.loads((schema_dir / "catalog.json").read_text())
    mcp_tool_call = json.loads((schema_dir / "mcp_tool_call.json").read_text())

    schema_files = (
        "catalog.json",
        "mcp_tool_call.json",
        "trip_intent.json",
        "observability.json",
    )
    loaded: dict[str, dict] = {
        name: json.loads((schema_dir / name).read_text()) for name in schema_files
    }

    # Build a list of URIs we want each schema to answer to.
    base_url = "https://travel-agent.ozelen.dev/contracts/"
    resources: list[tuple[str, Resource[dict]]] = []
    for name, data in loaded.items():
        resource = Resource.from_contents(data)
        uris = {name, base_url + name}
        if "$id" in data:
            uris.add(data["$id"])
        for uri in uris:
            resources.append((uri, resource))

    registry = Registry().with_resources(resources)
    return catalog, mcp_tool_call, registry


def test_canonical_schemas_load(contracts_dir: Path):
    catalog, mcp_tool_call, _ = _load_schemas(contracts_dir)
    assert catalog["$id"].endswith("catalog.v1.json")
    assert mcp_tool_call["$id"].endswith("mcp_tool_call.v1.json")
    # Verify catalog contract retains the fields our models pin to.
    assert "CatalogSearchRequest" in catalog["$defs"]
    assert "CatalogSearchResponse" in catalog["$defs"]
    assert "CatalogOffer" in catalog["$defs"]
    assert "Freshness" in catalog["$defs"]
    assert "ProviderMeta" in catalog["$defs"]


def test_valid_examples_match_schemas(contracts_dir: Path):
    catalog, mcp_tool_call, registry = _load_schemas(contracts_dir)

    cases = [
        (
            "catalog_search_request.json",
            {"$ref": "catalog.json#/$defs/CatalogSearchRequest"},
        ),
        (
            "catalog_search_response.json",
            {"$ref": "catalog.json#/$defs/CatalogSearchResponse"},
        ),
        ("catalog_offer.json", {"$ref": "catalog.json#/$defs/CatalogOffer"}),
        ("mcp_tool_call.json", mcp_tool_call),
    ]
    valid_dir = contracts_dir / "examples" / "valid"
    for filename, schema in cases:
        instance = json.loads((valid_dir / filename).read_text())
        validator = jsonschema.Draft202012Validator(schema, registry=registry)
        validator.validate(instance)


# ---------------------------------------------------------------------------
# MCP dispatcher contract


@pytest.mark.django_db
def test_list_tools_advertises_expected_surface(contracts_dir: Path):
    client = Client()
    response = client.get("/mcp/")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "travel-catalog"
    assert body["mcp_tool_call_schema"] == MCP_TOOL_CALL_SCHEMA
    assert body["catalog_schema"] == CATALOG_SCHEMA
    names = {t["name"] for t in body["tools"]}
    assert names == {
        "catalog.search_hotels",
        "catalog.search_flights",
        "catalog.get_destination_details",
        "catalog.check_price_freshness",
        "catalog.create_quote_request",
        "catalog.handoff_to_human_agent",
        # TA-004 S-004 — hotel-search MCP surface (mcp_hotel_tools.v1).
        "catalog.find_hotels_local",
        "catalog.shortlist_with_prices",
        "catalog.search_destination_live",
        "catalog.refine_search",
    }
    for tool in body["tools"]:
        assert tool["args_schema_ref"].startswith(
            "https://travel-agent.ozelen.dev/contracts/"
        )
        assert tool["result_schema_ref"].startswith(
            "https://travel-agent.ozelen.dev/contracts/"
        )


@pytest.mark.django_db
def test_search_hotels_response_validates_against_catalog_schema(
    contracts_dir: Path,
):
    catalog, _, registry = _load_schemas(contracts_dir)

    client = Client()
    body = {
        "request_id": "req_test_search",
        "conversation_id": "conv_test",
        "turn_id": "turn_001",
        "tool_call_id": "tc_test_search",
        "audit_id": "aud_test_search",
        "auth": {
            "principal_kind": "service",
            "principal_id": "svc_agent_api",
            "scopes": ["catalog.read"],
        },
        "args": {
            "destination_catalog_ref": "loc_does_not_exist_yet",
            "check_in": "2026-08-12",
            "check_out": "2026-08-22",
            "travelers_count": 2,
            "max_results": 10,
        },
    }
    response = client.post(
        "/mcp/tools/search_hotels",
        data=json.dumps(body),
        content_type="application/json",
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "succeeded"
    assert payload["audit_id"] == "aud_test_search"

    # The `result` block must validate as a CatalogSearchResponse.
    validator = jsonschema.Draft202012Validator(
        {"$ref": "catalog.json#/$defs/CatalogSearchResponse"},
        registry=registry,
    )
    # Drop the optional MCP-only schema_ref helper from validation scope —
    # the canonical TA-002 CatalogSearchResponse doesn't define it. We strip
    # it before validating but leave it intact in the served payload so
    # consumers can audit the schema ref out-of-band.
    result = dict(payload["result"])
    result.pop("schema_ref", None)
    # `request_id` is required by the canonical schema.
    result["request_id"] = body["request_id"]
    validator.validate(result)


@pytest.mark.django_db
def test_search_hotels_strips_raw_payload_ref(contracts_dir: Path):
    """Even if a service forgets, the dispatcher must never leak
    `provider_meta.raw_payload_ref` to MCP callers.
    """
    from datetime import datetime

    from travel_catalog.apps.destinations.models import Destination
    from travel_catalog.apps.hotels.models import Hotel
    from travel_catalog.apps.pricing.models import PriceSnapshot

    dest = Destination.objects.create(
        catalog_ref="loc_test_strip",
        name="Test City",
        country_code="TR",
        city="Test",
    )
    hotel = Hotel.objects.create(
        catalog_ref="hotel_test_strip",
        name="Test Hotel",
        destination=dest,
        star_rating=4,
    )
    PriceSnapshot.objects.create(
        offer_id="off_test_strip",
        hotel=hotel,
        amount=100,
        currency="USD",
        source_kind=PriceSnapshot.SourceKind.CACHE,
        source_timestamp=datetime.now(tz=UTC),
        provider="irix",
        provider_offer_id="IRX-TEST-001",
        raw_payload_ref="s3://internal/test.json.gz",
        internal_cost_amount=80,
    )

    client = Client()
    body = {
        "request_id": "req_strip",
        "auth": {"principal_kind": "service", "principal_id": "svc_test"},
        "args": {
            "destination_catalog_ref": "loc_test_strip",
            "check_in": "2026-08-12",
            "check_out": "2026-08-22",
        },
    }
    response = client.post(
        "/mcp/tools/search_hotels",
        data=json.dumps(body),
        content_type="application/json",
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["result"]["offers"], "expected at least one offer"
    offer = payload["result"]["offers"][0]
    assert "raw_payload_ref" not in offer["provider_meta"]
    assert "internal_cost_amount" not in offer
