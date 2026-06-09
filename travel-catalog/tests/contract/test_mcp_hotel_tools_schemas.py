"""Contract tests for ``mcp_hotel_tools.json``.

For each of the four ``catalog.*`` tools:

  1. Load the JSON Schema (with cross-file ``$ref`` resolution for the
     ``catalog.json`` Freshness / CatalogOffer references).
  2. Build a sample input the pydantic model accepts.
  3. Validate it against ``tools.<name>.input``.
  4. Build a sample output the pydantic model produces.
  5. Validate it against ``tools.<name>.output``.

If either side drifts — JSON Schema in ``docs/contracts/`` or pydantic
in ``mcp_tools/schemas.py`` — this test fails loudly. That's by design;
the JSON Schema is the cross-service contract Agent C consumes.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry, Resource

from travel_catalog.apps.mcp_tools.schemas import (
    CatalogFreshness,
    CatalogHotelLocation,
    CatalogHotelOffer,
    CatalogOfferModel,
    CatalogPrice,
    CatalogProviderMeta,
    FindHotelsLocalInput,
    FindHotelsLocalOutput,
    LocalHotelCandidate,
    RefineFilters,
    RefineSearchInput,
    RefineSearchOutput,
    SearchDestinationLiveInput,
    SearchDestinationLiveOutput,
    SearchRunState,
    ShortlistWithPricesInput,
    ShortlistWithPricesOutput,
)


# ---------------------------------------------------------------------------
# JSON-schema loader (mirrors test_mcp_tool_shapes.py).


def _load_registry(contracts_dir: Path) -> tuple[dict, Registry]:
    """Load mcp_hotel_tools + cross-referenced schemas into a Registry.

    The hotel tools schema uses LOCAL ``#/$defs/<X>`` refs inside its
    tool sub-schemas (e.g. ``tools.catalog.shortlist_with_prices.input``
    references ``#/$defs/OccupancyInput``). Those refs only resolve when
    the *whole* file is the registered resource — they won't resolve if
    we hand the tool's input sub-schema directly to the validator.

    So we register ``mcp_hotel_tools.json`` (and its cross-file
    dependencies) and validate via a ``{"$ref": "mcp_hotel_tools.json#/tools/.../input"}``
    pointer. Jsonschema then resolves both the local and cross-file refs
    against the registry.
    """
    schema_dir = contracts_dir / "json-schema"
    hotel_tools = json.loads((schema_dir / "mcp_hotel_tools.json").read_text())

    schema_files = (
        "mcp_hotel_tools.json",
        "catalog.json",
        "trip_intent.json",
        "observability.json",
    )
    loaded: dict[str, dict] = {
        name: json.loads((schema_dir / name).read_text()) for name in schema_files
    }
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
    return hotel_tools, registry


def _ref_for(tool_name: str, side: str) -> dict:
    """Return a ``$ref`` pointing at ``tools.<tool>.<input|output>`` inside
    the registered ``mcp_hotel_tools.json``. JSON Pointer requires
    escaping the ``.`` in tool names — Draft 2020-12 treats them as
    plain chars, so the only escapes we need are ``~`` and ``/``."""
    assert side in {"input", "output"}
    return {"$ref": f"mcp_hotel_tools.json#/tools/{tool_name}/{side}"}


def _validate(instance: dict, schema: dict, registry: Registry) -> None:
    validator = jsonschema.Draft202012Validator(schema, registry=registry)
    validator.validate(instance)


# ---------------------------------------------------------------------------
# Sample factories.


def _occupancy() -> dict:
    return {
        "leader_nationality_iso": "US",
        "rooms": [{"adults": 2, "children_ages": [10]}],
        "complete_offers_only": False,
    }


def _freshness_model() -> CatalogFreshness:
    now = datetime.now(tz=timezone.utc).isoformat()
    return CatalogFreshness(captured_at=now, source_kind="live")


def _offer_model(offer_id: str = "off_x") -> CatalogOfferModel:
    return CatalogOfferModel(
        offer_id=offer_id,
        product="hotel",
        hotel=CatalogHotelOffer(
            offer_id=offer_id,
            name="Test Hotel",
            location=CatalogHotelLocation(name="addr"),
            hotel_class=5,
            board_basis="BB",
            check_in="2026-09-01",
            check_out="2026-09-08",
            rooms=1,
            price=CatalogPrice(amount=480.0, currency="USD"),
            refundable=True,
        ),
        freshness=_freshness_model(),
        provider_meta=CatalogProviderMeta(provider="irix", provider_offer_id="1001"),
    )


# ---------------------------------------------------------------------------
# find_hotels_local


def test_find_hotels_local_input_output_match_schema(contracts_dir):
    _, registry = _load_registry(contracts_dir)

    raw_input = {
        "destination": {"city": {"natural_key": "irix:city:101"}},
        "min_class": 4,
        "max_class": 5,
        "page": 1,
        "page_size": 20,
    }
    # pydantic accepts it
    FindHotelsLocalInput.model_validate(raw_input)
    _validate(raw_input, _ref_for("catalog.find_hotels_local", "input"), registry)

    sample_output = FindHotelsLocalOutput(
        candidates=[
            LocalHotelCandidate(
                hotel_natural_key="irix:hotel:1001",
                name="Hotel One",
                stars=5,
                country_natural_key="iso:TR",
                city_natural_key="irix:city:antalya",
                latitude=36.85,
                longitude=30.78,
                facility_summary=[],
                category_summary=[],
                distance_km=None,
            )
        ],
        page=1,
        page_size=20,
        total=1,
        has_more=False,
        freshness=_freshness_model(),
    )
    payload = sample_output.model_dump(mode="json")
    _validate(payload, _ref_for("catalog.find_hotels_local", "output"), registry)


# Note on serialization for contract validation:
#
# TA-002 schemas treat some optional fields as omit-when-absent rather
# than nullable. ``CatalogFreshness.expires_at`` is one example — it
# uses ``{"type": "string"}`` without ``null``. We enforce this on the
# wire via the ``CatalogFreshness.model_dump`` override in
# ``mcp_tools/schemas.py``; the validator below sees the same shape the
# MCP HTTP boundary returns.


# ---------------------------------------------------------------------------
# shortlist_with_prices


def test_shortlist_with_prices_input_output_match_schema(contracts_dir):
    _, registry = _load_registry(contracts_dir)

    raw_input = {
        "hotel_natural_keys": ["irix:hotel:1001", "irix:hotel:1002"],
        "check_in": "2026-09-01",
        "check_out": "2026-09-08",
        "occupancy": _occupancy(),
        "currency": "USD",
        "refundable_only": True,
        "board_basis": ["BB", "HB"],
    }
    ShortlistWithPricesInput.model_validate(raw_input)
    _validate(raw_input, _ref_for("catalog.shortlist_with_prices", "input"), registry)

    sample_output = ShortlistWithPricesOutput(
        offers=[_offer_model("off_1001")],
        requested_count=2,
        returned_count=1,
        no_availability=["irix:hotel:1002"],
        cached_hits=0,
        live_calls=1,
        freshness=_freshness_model(),
        warnings=[],
    )
    _validate(
        sample_output.model_dump(mode="json"),
        _ref_for("catalog.shortlist_with_prices", "output"),
        registry,
    )


# ---------------------------------------------------------------------------
# search_destination_live


def test_search_destination_live_input_output_match_schema(contracts_dir):
    _, registry = _load_registry(contracts_dir)

    raw_input = {
        "destination": {
            "geofence": {
                "latitude": 36.8841,
                "longitude": 30.7056,
                "radius_km": 25,
            }
        },
        "check_in": "2026-09-01",
        "check_out": "2026-09-08",
        "occupancy": _occupancy(),
        "currency": "USD",
        "wait_for_ready": False,
        "sort": "price",
    }
    SearchDestinationLiveInput.model_validate(raw_input)
    _validate(raw_input, _ref_for("catalog.search_destination_live", "input"), registry)

    sample_output = SearchDestinationLiveOutput(
        run=SearchRunState(
            search_run_id="2bbf9d56-7fae-4f4c-9c3e-9b9f1f0a1234",
            status="ready",
            progress_percent=100,
            total_hotels=42,
            total_offers=128,
            expires_at=datetime.now(tz=timezone.utc).isoformat(),
        ),
        partial_offers=[_offer_model("off_partial_1")],
        freshness=_freshness_model(),
    )
    _validate(
        sample_output.model_dump(mode="json"),
        _ref_for("catalog.search_destination_live", "output"),
        registry,
    )


# ---------------------------------------------------------------------------
# refine_search


def test_refine_search_input_output_match_schema(contracts_dir):
    _, registry = _load_registry(contracts_dir)

    raw_input = {
        "search_run_id": "2bbf9d56-7fae-4f4c-9c3e-9b9f1f0a1234",
        "filters": {
            "price_range": {"min": 100, "max": 500},
            "refundable_only": True,
            "classifications": [4, 5],
        },
        "sort": "price",
        "page": 1,
        "page_size": 20,
    }
    RefineSearchInput.model_validate(raw_input)
    _validate(raw_input, _ref_for("catalog.refine_search", "input"), registry)

    sample_output = RefineSearchOutput(
        offers=[_offer_model("off_refine_1")],
        page=1,
        page_size=20,
        total=1,
        has_more=False,
        freshness=_freshness_model(),
    )
    _validate(
        sample_output.model_dump(mode="json"),
        _ref_for("catalog.refine_search", "output"),
        registry,
    )


# ---------------------------------------------------------------------------
# Negative cases — confirm bad inputs fail BOTH pydantic AND JSON Schema.


def test_find_hotels_local_rejects_destination_with_multiple_keys(contracts_dir):
    _, registry = _load_registry(contracts_dir)
    bad = {
        "destination": {
            "city": {"natural_key": "irix:city:101"},
            "region": {"natural_key": "irix:region:202"},
        }
    }
    with pytest.raises(Exception):
        FindHotelsLocalInput.model_validate(bad)
    with pytest.raises(jsonschema.ValidationError):
        _validate(bad, _ref_for("catalog.find_hotels_local", "input"), registry)


def test_shortlist_rejects_bad_currency(contracts_dir):
    _, registry = _load_registry(contracts_dir)
    bad = {
        "hotel_natural_keys": ["irix:hotel:1001"],
        "check_in": "2026-09-01",
        "check_out": "2026-09-08",
        "occupancy": _occupancy(),
        "currency": "usd",  # lower-case fails ^[A-Z]{3}$
    }
    with pytest.raises(Exception):
        ShortlistWithPricesInput.model_validate(bad)
    with pytest.raises(jsonschema.ValidationError):
        _validate(bad, _ref_for("catalog.shortlist_with_prices", "input"), registry)
