"""Contract test — the 4 MCP hotel tools round-trip through pydantic + JSON Schema.

We load ``mcp_hotel_tools.json`` once, then for each tool:

1. Build a minimal valid input via the pydantic model in
   :mod:`agent_api.mcp.types`.
2. Validate it against the tool's ``input`` JSON Schema.
3. Construct a minimal valid output via the pydantic model.
4. Validate it against the tool's ``output`` JSON Schema.

The test fails loudly if Agent A and Agent C drift on either side of
the contract.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from agent_api.mcp.types import (
    AccommodationDestination,
    CatalogOfferProjection,
    CityDestination,
    CityRef,
    FindHotelsLocalInput,
    FindHotelsLocalOutput,
    Freshness,
    LocalHotelCandidate,
    OccupancyInput,
    RefineSearchInput,
    RefineSearchOutput,
    Room,
    SearchDestinationLiveInput,
    SearchDestinationLiveOutput,
    SearchRunState,
    ShortlistWithPricesInput,
    ShortlistWithPricesOutput,
)
from tests.conftest import CONTRACTS_DIR

_SCHEMA_PATH: Path = CONTRACTS_DIR / "json-schema" / "mcp_hotel_tools.json"


def _registry() -> Registry:
    resources = []
    schemas_dir = CONTRACTS_DIR / "json-schema"
    for path in schemas_dir.glob("*.json"):
        contents = json.loads(path.read_text())
        contents = {k: v for k, v in contents.items() if k != "$id"}
        resources.append(
            (path.name, Resource.from_contents(contents, default_specification=DRAFT202012))
        )
    return Registry().with_resources(resources)


def _validators_for(tool_name: str) -> tuple[Draft202012Validator, Draft202012Validator]:
    raw = json.loads(_SCHEMA_PATH.read_text())
    defs = raw.get("$defs", {})
    spec = raw["tools"][tool_name]
    registry = _registry()
    in_schema = {"$defs": defs, **spec["input"]}
    out_schema = {"$defs": defs, **spec["output"]}
    return (
        Draft202012Validator(in_schema, registry=registry),
        Draft202012Validator(out_schema, registry=registry),
    )


def _freshness_dict() -> dict[str, Any]:
    now = datetime.now(tz=UTC)
    return {
        "captured_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=10)).isoformat(),
        "source_kind": "live",
    }


def _hotel_offer_dict() -> dict[str, Any]:
    today = date.today()
    return {
        "schema_version": "catalog_offer.v1",
        "offer_id": "off_test_1",
        "product": "hotel",
        "hotel": {
            "offer_id": "off_test_1",
            "name": "Contract Resort",
            "location": {"name": "Contract City", "country_code": "AE"},
            "check_in": today.isoformat(),
            "check_out": (today + timedelta(days=5)).isoformat(),
            "price": {"amount": 1234.0, "currency": "USD", "per": "total"},
        },
        "freshness": _freshness_dict(),
        "provider_meta": {"provider": "test", "provider_offer_id": "TST-1"},
    }


@pytest.mark.contract
def test_find_hotels_local_roundtrip() -> None:
    in_validator, out_validator = _validators_for("catalog.find_hotels_local")

    payload = FindHotelsLocalInput(
        destination=CityDestination(city=CityRef(natural_key="irix:city:42")),
        page=1,
        page_size=50,
    )
    in_dict = payload.model_dump(mode="json", exclude_none=True)
    in_validator.validate(in_dict)

    candidate = LocalHotelCandidate(
        hotel_natural_key="irix:hotel:101", name="Test Hotel"
    )
    output = FindHotelsLocalOutput(
        candidates=[candidate],
        page=1,
        page_size=50,
        total=1,
        has_more=False,
        freshness=Freshness.model_validate(_freshness_dict()),
    )
    out_validator.validate(output.model_dump(mode="json", exclude_none=True))


@pytest.mark.contract
def test_shortlist_with_prices_roundtrip() -> None:
    in_validator, out_validator = _validators_for("catalog.shortlist_with_prices")

    payload = ShortlistWithPricesInput(
        hotel_natural_keys=["irix:hotel:101", "irix:hotel:102"],
        check_in=date(2026, 7, 1),
        check_out=date(2026, 7, 8),
        occupancy=OccupancyInput(
            leader_nationality_iso="GB", rooms=[Room(adults=2)]
        ),
        currency="USD",
    )
    in_validator.validate(payload.model_dump(mode="json", exclude_none=True))

    output = ShortlistWithPricesOutput(
        offers=[CatalogOfferProjection.model_validate(_hotel_offer_dict())],
        requested_count=2,
        returned_count=1,
        no_availability=["irix:hotel:102"],
        cached_hits=0,
        live_calls=2,
        freshness=Freshness.model_validate(_freshness_dict()),
    )
    out_validator.validate(output.model_dump(mode="json", exclude_none=True))


@pytest.mark.contract
def test_search_destination_live_roundtrip() -> None:
    in_validator, out_validator = _validators_for("catalog.search_destination_live")

    payload = SearchDestinationLiveInput(
        destination=AccommodationDestination(accommodation=["irix:hotel:101"]),
        check_in=date(2026, 7, 1),
        check_out=date(2026, 7, 8),
        occupancy=OccupancyInput(
            leader_nationality_iso="DE", rooms=[Room(adults=2, children_ages=[8])]
        ),
        currency="EUR",
        wait_for_ready=True,
    )
    in_validator.validate(payload.model_dump(mode="json", exclude_none=True))

    output = SearchDestinationLiveOutput(
        run=SearchRunState(
            search_run_id="123e4567-e89b-12d3-a456-426614174000",
            status="ready",
            progress_percent=100,
        ),
        partial_offers=[CatalogOfferProjection.model_validate(_hotel_offer_dict())],
        freshness=Freshness.model_validate(_freshness_dict()),
    )
    out_validator.validate(output.model_dump(mode="json", exclude_none=True))


@pytest.mark.contract
def test_refine_search_roundtrip() -> None:
    in_validator, out_validator = _validators_for("catalog.refine_search")

    payload = RefineSearchInput(
        search_run_id="123e4567-e89b-12d3-a456-426614174000",
        page=1,
        page_size=20,
    )
    in_validator.validate(payload.model_dump(mode="json", exclude_none=True))

    output = RefineSearchOutput(
        offers=[CatalogOfferProjection.model_validate(_hotel_offer_dict())],
        page=1,
        page_size=20,
        total=1,
        has_more=False,
        freshness=Freshness.model_validate(_freshness_dict()),
    )
    out_validator.validate(output.model_dump(mode="json", exclude_none=True))
